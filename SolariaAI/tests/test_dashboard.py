import re
from html.parser import HTMLParser
from http.client import HTTPConnection
from pathlib import Path

import pytest
from test_http_service import running_service

from solaria_classifier.http_service import WEB_ASSETS


def get(server, path, method="GET"):
    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        connection.request(method, path)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


@pytest.mark.parametrize("path", WEB_ASSETS)
def test_public_dashboard_assets_never_contain_private_token(path):
    with running_service() as server:
        status, headers, body = get(server, path)
        assert status == 200
        assert headers["Content-Type"] == WEB_ASSETS[path][1]
        assert int(headers["Content-Length"]) == len(body)
        assert headers["Cache-Control"] == "no-store"
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["X-Frame-Options"] == "DENY"
        assert "connect-src 'self'" in headers["Content-Security-Policy"]
        assert b"test-private-token" not in body
        assert b"localStorage" not in body and b"sessionStorage" not in body


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/v1/health"),
        ("POST", "/v1/classify"),
        ("GET", "/v1/reviews"),
        ("GET", "/v1/reviews/" + "a" * 32),
        ("POST", "/v1/reviews/" + "a" * 32 + "/override"),
        ("POST", "/v1/reviews/" + "a" * 32 + "/ack"),
        ("POST", "/"),
        ("GET", "/assets/../http_service.py"),
        ("GET", "/assets/missing.js"),
        ("GET", "/?token=test-private-token"),
    ],
)
def test_dashboard_does_not_bypass_api_auth_or_serve_arbitrary_paths(method, path):
    with running_service() as server:
        status, _, body = get(server, path, method)
        assert status == 401
        assert b"UNAUTHORIZED" in body
        assert b"test-private-token" not in body


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.attrs_by_id = {}
        self.assets = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
            self.attrs_by_id[attrs["id"]] = attrs
        if tag == "script":
            self.assets.append(attrs["src"])
        if tag == "link" and attrs.get("rel") == "stylesheet":
            self.assets.append(attrs["href"])


def test_dashboard_contains_help_controls_and_local_assets():
    with running_service() as server:
        _, _, body = get(server, "/")
        parser = PageParser()
        parser.feed(body.decode("utf-8"))
        assert len(parser.ids) == len(set(parser.ids))
        assert {
            "token",
            "connect-form",
            "mock-warning",
            "review-mock-warning",
            "review-feed",
            "review-panel",
            "review-empty",
            "review-content",
            "clear-selection",
            "expand-all",
            "collapse-all",
            "override-form",
            "override-label",
            "history",
            "tab-scans",
            "tab-training",
            "workspace-scans",
            "workspace-training",
            "header-training-badge",
            "training-tab-badge",
            "view-classroom",
            "view-developer",
            "panel-classroom",
            "panel-developer",
            "train-run-select",
            "train-refresh",
            "train-start-form",
            "train-mode",
            "train-epochs",
            "train-pretrained",
            "train-pretrained-note",
            "training-pretrained-badge",
            "train-warnings-banner",
            "dev-hp-pretrained",
            "train-start-btn",
            "train-stop-btn",
            "train-progress-bar",
            "epoch-scrubber",
            "scrubber-play",
            "scrubber-follow",
            "tracked-gallery",
            "classroom-acc-canvas",
            "dataset-balance-canvas",
            "preprocessing-strip",
            "augmentation-showcase",
            "dev-loss-canvas",
            "dev-acc-canvas",
            "confusion-matrix-table",
            "coverage-table",
            "per-class-table",
            "misclassified-grid",
        } <= set(parser.ids)
        assert "hidden" not in parser.attrs_by_id["review-panel"]
        assert "hidden" not in parser.attrs_by_id["workspace-scans"]
        assert "hidden" in parser.attrs_by_id["workspace-training"]
        assert not {"image-file", "classify", "sample", "scenario"} & set(parser.ids)
        assert b'type="file"' not in body
        assert b"Students scan their drawings in Minecraft" in body
        assert body.count(b"Synthetic result, not real recognition.") == 2
        assert set(parser.assets) == {
            "/assets/tokens.css",
            "/assets/dashboard.css",
            "/assets/training.css",
            "/assets/training-readability.css",
            "/assets/dashboard.js",
            "/assets/training.js",
        }
        assert b"SOLARIA_STARTUP_TOKEN" in body
        assert b"UNAUTHORIZED" in body


def test_teacher_script_matches_markup_and_never_submits_images():
    web = Path(__file__).parents[1] / "solaria_classifier" / "web"
    parser = PageParser()
    html_text = (web / "index.html").read_text(encoding="utf-8")
    parser.feed(html_text)
    assert not re.search(r"\sstyle\s*=", html_text, re.IGNORECASE)

    script = (web / "dashboard.js").read_text(encoding="utf-8")
    assert set(re.findall(r'el\("([\w-]+)"\)', script)) <= set(parser.ids)
    assert 'el("mock-warning").hidden = !health.mock;' in script
    assert 'el("review-mock-warning").hidden = !p.mock;' in script
    assert "student_id" in script
    assert "/v1/reviews" in script and "/override" in script
    assert "/v1/classify" not in script
    assert "innerHTML" not in script
    assert "localStorage" not in script and "sessionStorage" not in script
    assert ".style." not in script

    training_script = (web / "training.js").read_text(encoding="utf-8")
    assert set(re.findall(r'el\("([\w-]+)"\)', training_script)) <= set(parser.ids)
    assert "/v1/training/status" in training_script
    assert "/v1/training/start" in training_script
    assert "/v1/training/cancel" in training_script
    assert "/v1/classify" not in training_script
    assert "innerHTML" not in training_script
    assert "localStorage" not in training_script and "sessionStorage" not in training_script
    assert ".style." not in training_script
    assert "defs.pretrained" in training_script
    assert "pretrained:" in training_script
    assert "dataset_warnings" in training_script


def test_dashboard_assets_are_strictly_offline():
    web = Path(__file__).parents[1] / "solaria_classifier" / "web"
    tokens = (web / "tokens.css").read_text(encoding="utf-8")
    for token in (
        "--solaria-panel-bg",
        "--solaria-bevel-hi",
        "--solaria-cyan",
        "--solaria-focus-on-light",
        "--solaria-focus-on-dark",
        "--solaria-chart-bg",
        "--solaria-cm-0-bg",
        "--solaria-cm-5-bg",
    ):
        assert token in tokens

    filenames = {filename for filename, _ in WEB_ASSETS.values()} | {
        "index.html",
        "tokens.css",
        "dashboard.css",
        "dashboard.js",
        "training.css",
        "training-readability.css",
        "training.js",
    }
    for filename in sorted(filenames):
        content = (web / filename).read_text(encoding="utf-8")
        assert not re.search(r"https?://", content, re.IGNORECASE), filename
        if filename.endswith((".html", ".css")):
            assert not re.search(
                r"(?:@import\b|url\(\s*['\"]?https?://|//[^\s*])", content, re.IGNORECASE
            ), filename


def _wcag_contrast_ratio(hex_fg: str, hex_bg: str) -> float:
    def luminance(hex_color: str) -> float:
        rgb = [int(hex_color[i : i + 2], 16) / 255.0 for i in (1, 3, 5)]
        linear = [
            c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb
        ]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    bright, dark = sorted([luminance(hex_fg), luminance(hex_bg)], reverse=True)
    return (bright + 0.05) / (dark + 0.05)


def test_dashboard_token_contrast_meets_wcag_aa():
    tokens_css = (
        Path(__file__).parents[1] / "solaria_classifier" / "web" / "tokens.css"
    ).read_text(encoding="utf-8")
    tokens = dict(re.findall(r"(--solaria-[\w-]+):\s*(#[0-9A-Fa-f]{6})\s*;", tokens_css))

    pairs = [
        ("--solaria-ink", "--solaria-backdrop"),
        ("--solaria-ink-muted", "--solaria-backdrop"),
        ("--solaria-ink-link", "--solaria-backdrop"),
        ("--solaria-ink", "--solaria-panel-bg"),
        ("--solaria-ink-muted", "--solaria-panel-bg"),
        ("--solaria-ink", "--solaria-review-bg"),
        ("--solaria-ink-muted", "--solaria-review-bg"),
        ("--solaria-ink", "--solaria-well-light"),
        ("--solaria-ink-well-muted", "--solaria-well-light"),
        ("--solaria-ink-code", "--solaria-well-light"),
        ("--solaria-ink-link", "--solaria-panel-bg"),
        ("--solaria-ink-link", "--solaria-well-light"),
        ("--solaria-ink", "--solaria-group-header-top"),
        ("--solaria-ink", "--solaria-group-header-bot"),
        ("--solaria-ink", "--solaria-group-header-hover-top"),
        ("--solaria-ink", "--solaria-group-header-hover-bot"),
        ("--solaria-ink-link", "--solaria-group-header-top"),
        ("--solaria-ink-link", "--solaria-group-header-bot"),
        ("--solaria-ink-input", "--solaria-input-bg"),
        ("--solaria-ink-placeholder", "--solaria-input-bg"),
        ("--solaria-cta-ink", "--solaria-cta-top"),
        ("--solaria-cta-ink", "--solaria-cta-bot"),
        ("--solaria-cta-ink", "--solaria-cta-hover-top"),
        ("--solaria-cta-ink", "--solaria-cta-hover-bot"),
        ("--solaria-btn-ink", "--solaria-btn-top"),
        ("--solaria-btn-ink", "--solaria-btn-bot"),
        ("--solaria-btn-ink", "--solaria-btn-hover-top"),
        ("--solaria-btn-ink", "--solaria-btn-hover-bot"),
        ("--solaria-dis-ink", "--solaria-dis-top"),
        ("--solaria-dis-ink", "--solaria-dis-bot"),
        ("--solaria-ink", "--solaria-row-bg"),
        ("--solaria-ink", "--solaria-row-hover"),
        ("--solaria-row-active-ink", "--solaria-row-active-bg"),
        ("--solaria-badge-ink", "--solaria-badge-bg"),
        ("--solaria-badge-ok-ink", "--solaria-badge-ok-bg"),
        ("--solaria-notice-info-ink", "--solaria-notice-info-bg"),
        ("--solaria-notice-ok-ink", "--solaria-notice-ok-bg"),
        ("--solaria-notice-warn-ink", "--solaria-notice-warn-bg"),
        ("--solaria-notice-err-ink", "--solaria-notice-err-bg"),
        ("--solaria-phase-active-ink", "--solaria-phase-active-bg"),
        ("--solaria-demo-ink", "--solaria-demo-bg"),
        ("--solaria-chart-axis", "--solaria-chart-bg"),
        ("--solaria-chart-train", "--solaria-chart-bg"),
        ("--solaria-chart-val", "--solaria-chart-bg"),
        ("--solaria-chart-f1", "--solaria-chart-bg"),
        ("--solaria-chart-loss-val", "--solaria-chart-bg"),
        ("--solaria-chart-train", "--solaria-chart-warmup-band"),
        ("--solaria-chart-val", "--solaria-chart-finetune-band"),
        ("--solaria-split-ink", "--solaria-split-train"),
        ("--solaria-split-ink", "--solaria-split-val"),
        ("--solaria-split-ink", "--solaria-split-test"),
        ("--solaria-cm-0-ink", "--solaria-cm-0-bg"),
        ("--solaria-cm-1-ink", "--solaria-cm-1-bg"),
        ("--solaria-cm-2-ink", "--solaria-cm-2-bg"),
        ("--solaria-cm-3-ink", "--solaria-cm-3-bg"),
        ("--solaria-cm-4-ink", "--solaria-cm-4-bg"),
        ("--solaria-cm-5-ink", "--solaria-cm-5-bg"),
    ]
    for fg, bg in pairs:
        ratio = _wcag_contrast_ratio(tokens[fg], tokens[bg])
        assert ratio >= 4.5, f"{fg} ({tokens[fg]}) on {bg} ({tokens[bg]}) = {ratio:.2f}:1"
