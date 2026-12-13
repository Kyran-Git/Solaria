import json
import re
import shutil
import subprocess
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
            "/assets/dashboard.js",
            "/assets/training.js",
        }
        assert b"SOLARIA_STARTUP_TOKEN" in body
        assert b"UNAUTHORIZED" in body


def test_teacher_script_matches_markup_and_never_submits_images():
    web = Path(__file__).parents[1] / "solaria_classifier" / "web"
    assert not (web / "training-readability.css").exists()
    parser = PageParser()
    html_text = (web / "index.html").read_text(encoding="utf-8")
    assert "training-readability.css" not in html_text
    parser.feed(html_text)
    assert not re.search(r"\sstyle\s*=", html_text, re.IGNORECASE)
    assert "override-label-wrap" in parser.ids

    forbidden_js_patterns = (
        ("innerHTML", re.compile(r"\binnerHTML\b")),
        ("outerHTML", re.compile(r"\bouterHTML\b")),
        ("insertAdjacentHTML", re.compile(r"\binsertAdjacentHTML\b")),
        ("document.write", re.compile(r"\bdocument\.write\b")),
        ("eval(", re.compile(r"\beval\s*\(")),
        ("new Function", re.compile(r"\bnew\s+Function\b")),
        ("string setTimeout", re.compile(r"\bsetTimeout\s*\(\s*['\"`]")),
        ("string setInterval", re.compile(r"\bsetInterval\s*\(\s*['\"`]")),
        ("localStorage", re.compile(r"\blocalStorage\b")),
        ("sessionStorage", re.compile(r"\bsessionStorage\b")),
        (".style.", re.compile(r"\.style\.")),
    )
    for js_file in sorted(web.glob("*.js")):
        js_text = js_file.read_text(encoding="utf-8")
        for label, pattern in forbidden_js_patterns:
            assert not pattern.search(js_text), f"{js_file.name} contains forbidden pattern: {label}"

    script = (web / "dashboard.js").read_text(encoding="utf-8")
    assert set(re.findall(r'el\("([\w-]+)"\)', script)) <= set(parser.ids)
    assert 'el("mock-warning").hidden = !health.mock;' in script
    assert 'el("review-mock-warning").hidden = !p.mock;' in script
    assert "student_id" in script
    assert "/v1/reviews" in script and "/override" in script
    assert "/v1/classify" not in script
    assert 'addEventListener("visibilitychange"' in script
    assert 'addEventListener("pagehide", disconnect)' in script

    training_script = (web / "training.js").read_text(encoding="utf-8")
    assert set(re.findall(r'el\("([\w-]+)"\)', training_script)) <= set(parser.ids)
    assert "/v1/training/status" in training_script
    assert "/v1/training/start" in training_script
    assert "/v1/training/cancel" in training_script
    assert "/v1/classify" not in training_script
    assert "defs.pretrained" in training_script
    assert "pretrained:" in training_script
    assert "dataset_warnings" in training_script
    assert 'addEventListener("visibilitychange"' in training_script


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


def _run_web_js_harness(script_body: str) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node executable not available for JS unit harness")
    web = Path(__file__).parents[1] / "solaria_classifier" / "web"
    harness = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const webDir = process.argv[2];
const html = fs.readFileSync(path.join(webDir, "index.html"), "utf8");
const ids = [...html.matchAll(/\bid="([\w-]+)"/g)].map((m) => m[1]);

class FakeElement {
  constructor(tag, id = "") {
    this.tagName = String(tag || "div").toUpperCase();
    this.id = id;
    this.children = [];
    this.listeners = new Map();
    this.attrs = new Map();
    this.hidden = false;
    this.disabled = false;
    this.required = false;
    this.checked = false;
    this.value = "";
    this.className = "";
    this._text = "";
    this.parentElement = null;
    this.namespaceURI = "http://www.w3.org/2000/svg";
    this.clientWidth = 560;
  }
  get options() {
    return this.children.filter((c) => c.tagName === "OPTION");
  }
  get textContent() {
    if (this.children.length) {
      return this._text + this.children.map((c) => c.textContent).join("");
    }
    return this._text;
  }
  set textContent(v) {
    this._text = String(v == null ? "" : v);
    this.children = [];
  }
  append(...nodes) {
    for (const n of nodes) {
      if (n && n.tagName === "#FRAGMENT") {
        this.append(...n.children);
      } else if (n) {
        n.parentElement = this;
        this.children.push(n);
      }
    }
  }
  replaceChildren(...nodes) {
    this.children = [];
    this._text = "";
    this.append(...nodes);
  }
  addEventListener(type, fn) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(fn);
  }
  async dispatch(type, extra = {}) {
    const ev = {
      type,
      key: extra.key || "",
      target: this,
      preventDefault() {},
      ...extra,
    };
    for (const fn of this.listeners.get(type) || []) {
      await fn(ev);
    }
  }
  setAttribute(k, v) {
    this.attrs.set(k, String(v));
  }
  getAttribute(k) {
    return this.attrs.has(k) ? this.attrs.get(k) : null;
  }
  removeAttribute(k) {
    this.attrs.delete(k);
  }
  contains(node) {
    if (node === this) return true;
    return this.children.some((c) => c.contains && c.contains(node));
  }
  focus() {
    doc.activeElement = this;
  }
  querySelectorAll() {
    return [];
  }
  getContext() {
    return {
      setTransform() {},
      fillRect() {},
      fillText() {},
      beginPath() {},
      moveTo() {},
      lineTo() {},
      stroke() {},
      arc() {},
      fill() {},
      save() {},
      restore() {},
      setLineDash() {},
    };
  }
}

const byId = new Map();
for (const id of ids) {
  let tag = "div";
  if (id === "override-label" || id === "decision" || id.endsWith("-select") || id === "train-mode" || id === "train-backbone") tag = "select";
  else if (id === "token" || id === "override-note" || (id.startsWith("train-") && (id.includes("epochs") || id.includes("warmup") || id.includes("batch") || id.includes("seed") || id === "train-pretrained")) || id === "epoch-scrubber" || id === "scrubber-follow") tag = "input";
  else if (id.endsWith("-form")) tag = "form";
  else if (id.startsWith("btn-") || id.endsWith("-btn") || id === "connect" || id === "disconnect" || id === "refresh" || id === "connection-badge" || id === "connection-close" || id === "expand-all" || id === "collapse-all" || id === "clear-selection" || id === "save-override" || id === "train-refresh" || id === "scrubber-play" || id.startsWith("tab-") || id.startsWith("view-")) tag = "button";
  byId.set(id, new FakeElement(tag, id));
}
byId.get("decision").value = "approve";
byId.get("train-mode").value = "demo";
byId.get("train-epochs").value = "10";
byId.get("train-warmup").value = "2";
byId.get("train-batch-size").value = "8";
byId.get("train-seed").value = "42";
byId.get("train-backbone").value = "mobilenet_v3_small";
byId.get("train-pretrained").checked = true;
byId.get("scrubber-follow").checked = true;

const docListeners = new Map();
const doc = {
  hidden: false,
  activeElement: null,
  documentElement: new FakeElement("html"),
  getElementById: (id) => byId.get(id) || null,
  createElement: (tag) => new FakeElement(tag),
  createElementNS: (_ns, tag) => new FakeElement(tag),
  createTextNode: (t) => ({ tagName: "#TEXT", textContent: String(t), children: [] }),
  createDocumentFragment: () => new FakeElement("#FRAGMENT"),
  addEventListener(type, fn) {
    if (!docListeners.has(type)) docListeners.set(type, []);
    docListeners.get(type).push(fn);
  },
  async dispatch(type) {
    for (const fn of docListeners.get(type) || []) {
      await fn({ type, key: "", preventDefault() {} });
    }
  },
};

let nextTimerId = 1;
const activeTimeouts = new Map();
const activeIntervals = new Map();
const fetchLog = [];
const routes = new Map();
let rafQueue = [];

const win = {
  location: { host: "127.0.0.1:8000", origin: "http://127.0.0.1:8000" },
  matchMedia: () => ({ matches: false }),
  getComputedStyle: () => ({ getPropertyValue: () => "" }),
  addEventListener() {},
  requestAnimationFrame(fn) {
    rafQueue.push(fn);
  },
};

const ctx = {
  window: win,
  document: doc,
  getComputedStyle: win.getComputedStyle,
  requestAnimationFrame: win.requestAnimationFrame,
  Node: FakeElement,
  AbortController: class { abort() {} },
  Map, Set, Array, Object, Number, String, Boolean, Math, Date, JSON, Promise, Error,
  parseInt, encodeURIComponent,
  setTimeout(fn, ms) {
    const id = nextTimerId++;
    activeTimeouts.set(id, { id, fn, ms });
    return id;
  },
  clearTimeout(id) {
    activeTimeouts.delete(id);
  },
  setInterval(fn, ms) {
    const id = nextTimerId++;
    activeIntervals.set(id, { id, fn, ms });
    return id;
  },
  clearInterval(id) {
    activeIntervals.delete(id);
  },
  fetch: async (url, opts = {}) => {
    fetchLog.push({ url, method: opts.method || "GET", body: opts.body || null });
    const handler = routes.get(`${opts.method || "GET"} ${url}`) || routes.get(url);
    const data = handler ? handler(opts) : {};
    return { ok: true, status: 200, json: async () => data };
  },
};
win.window = win;

function flushMicrotasks() {
  return new Promise((resolve) => setImmediate(resolve));
}
async function fireTimeouts(filterMs) {
  const batch = [...activeTimeouts.values()].filter((t) => filterMs == null || t.ms === filterMs);
  for (const t of batch) {
    activeTimeouts.delete(t.id);
    t.fn();
  }
  await flushMicrotasks();
  await flushMicrotasks();
}

vm.runInNewContext(fs.readFileSync(path.join(webDir, "training.js"), "utf8"), ctx);
vm.runInNewContext(fs.readFileSync(path.join(webDir, "dashboard.js"), "utf8"), ctx);
ctx.byId = byId;
ctx.doc = doc;
ctx.routes = routes;
ctx.fetchLog = fetchLog;
ctx.activeTimeouts = activeTimeouts;
ctx.activeIntervals = activeIntervals;
ctx.flushMicrotasks = flushMicrotasks;
ctx.fireTimeouts = fireTimeouts;
ctx.rafQueue = rafQueue;

(async () => {
""" + script_body + r"""
})().then((out) => {
  process.stdout.write(JSON.stringify(out));
}).catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
    proc = subprocess.run(
        [node, "-", str(web)],
        input=harness,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"node harness exited {proc.returncode}:\n{proc.stderr}")
    return json.loads(proc.stdout)


def test_t7_unknown_and_reject_ui_behavior():
    result = _run_web_js_harness(r"""
const healthPayload = {
  api_version: "api_v1",
  status: "ok",
  model: "mock",
  mock: true,
  classes: ["earth", "mars", "saturn"],
  threshold: 0.6,
  queue: { in_flight: 0, pending: 0 },
};
let reviewsPayload = {
  reviews: [
    {
      scan_id: "1".repeat(32),
      student_id: "stu-1",
      received_at: "2026-12-13T00:00:00Z",
      prediction: {
        request_id: "req-1",
        label: "unknown",
        confidence: 0.35,
        mock: true,
        reason_code: "low_confidence",
        quality: { status: "pass", hint: "Clear drawing" },
        top3: [{ label: "saturn", confidence: 0.35 }],
      },
      revision: 0,
      final_label: "unknown",
      accepted: false,
      decider: "ai",
      overrides: [],
      application: null,
    },
    {
      scan_id: "2".repeat(32),
      student_id: "stu-2",
      received_at: "2026-12-13T00:01:00Z",
      prediction: {
        request_id: "req-2",
        label: "unknown",
        confidence: 0.3,
        mock: true,
        reason_code: "low_confidence",
        quality: { status: "pass", hint: "Clear drawing" },
        top3: [{ label: "mars", confidence: 0.3 }],
      },
      revision: 1,
      final_label: "earth",
      accepted: false,
      decider: "teacher",
      overrides: [{ label: "earth", accepted: false, note: "Draw rings", at: "2026-12-13T00:02:00Z" }],
      application: null,
    },
  ],
  retention: { capacity: 200, ttl_seconds: 7200 },
};
routes.set("GET /v1/health", () => healthPayload);
routes.set("GET /v1/reviews", () => reviewsPayload);
routes.set("GET /v1/training/dataset", () => ({ available: true, torch_available: false, defaults: { batch_size: 8 } }));
routes.set("GET /v1/training/runs", () => ({ runs: [] }));
routes.set("GET /v1/training/status", () => ({ state: "idle" }));
let capturedOverrideBody = null;
routes.set("POST /v1/reviews/" + "1".repeat(32) + "/override", (opts) => {
  capturedOverrideBody = JSON.parse(opts.body);
  return {
    review: {
      ...reviewsPayload.reviews[0],
      revision: 1,
      final_label: capturedOverrideBody.label,
      accepted: capturedOverrideBody.accepted,
      decider: "teacher",
      overrides: [{ label: capturedOverrideBody.label, accepted: false, note: capturedOverrideBody.note, at: "2026-12-13T00:03:00Z" }],
    },
  };
});

byId.get("token").value = "valid-token-123";
await byId.get("connect-form").dispatch("submit");
await flushMicrotasks();

const optionList = byId.get("override-label").options.map((o) => ({ value: o.value, disabled: o.disabled, text: o.textContent }));
function collectButtons(node, out = []) {
  if (!node) return out;
  if (node.tagName === "BUTTON") out.push(node);
  for (const c of node.children || []) collectButtons(c, out);
  return out;
}
const feedButtons = collectButtons(byId.get("review-feed"));

const unknownRow = feedButtons.find((b) => b.className.includes("scan-row") && b.textContent.includes("low_confidence"));
await unknownRow.dispatch("click");
const unknownInitial = {
  decision: byId.get("decision").value,
  labelValue: byId.get("override-label").value,
  wrapHidden: byId.get("override-label-wrap").hidden,
  saveDisabled: byId.get("save-override").disabled,
};

byId.get("override-label").value = "saturn";
await byId.get("override-label").dispatch("change");
const afterPick = { saveDisabled: byId.get("save-override").disabled };

byId.get("override-label").value = "";
byId.get("decision").value = "reject";
await byId.get("decision").dispatch("change");
const onReject = {
  wrapHidden: byId.get("override-label-wrap").hidden,
  labelDisabled: byId.get("override-label").disabled,
  labelRequired: byId.get("override-label").required,
  saveDisabled: byId.get("save-override").disabled,
};

byId.get("override-note").value = "Too faint";
await byId.get("override-form").dispatch("submit");
await flushMicrotasks();
await flushMicrotasks();

const feedAfter = collectButtons(byId.get("review-feed"));
const rejectedRow = feedAfter.find((b) => b.className.includes("scan-row") && b.textContent.includes("rejected") && b.textContent.includes("rev 1"));
const rejectedRowText = rejectedRow ? rejectedRow.textContent : "";
await rejectedRow.dispatch("click");
const rejectedDetail = {
  finalResult: byId.get("final-result").textContent,
  history: byId.get("history").textContent,
  decision: byId.get("decision").value,
  wrapHidden: byId.get("override-label-wrap").hidden,
};

return { optionList, unknownInitial, afterPick, onReject, capturedOverrideBody, rejectedRowText, rejectedDetail };
""")
    assert result["optionList"][0] == {"value": "", "disabled": True, "text": "Choose a Solar System body..."}
    assert result["unknownInitial"] == {"decision": "approve", "labelValue": "", "wrapHidden": False, "saveDisabled": True}
    assert result["afterPick"] == {"saveDisabled": False}
    assert result["onReject"] == {"wrapHidden": True, "labelDisabled": True, "labelRequired": False, "saveDisabled": False}
    assert result["capturedOverrideBody"]["label"] == "earth"
    assert result["capturedOverrideBody"]["accepted"] is False
    assert "earth" not in result["rejectedRowText"]
    assert "earth" not in result["rejectedDetail"]["finalResult"]
    assert "earth" not in result["rejectedDetail"]["history"]
    assert result["rejectedDetail"]["decision"] == "reject"
    assert result["rejectedDetail"]["wrapHidden"] is True


def test_t23_visibility_aware_polling():
    result = _run_web_js_harness(r"""
let scanCount = 0;
let trainingStatusCalls = 0;
routes.set("GET /v1/health", () => ({
  api_version: "api_v1", status: "ok", model: "mock", mock: true,
  classes: ["earth", "mars"], threshold: 0.6, queue: { in_flight: 0, pending: 0 },
}));
routes.set("GET /v1/reviews", () => ({
  reviews: Array.from({ length: scanCount }, (_, i) => ({
    scan_id: String(i + 1).padStart(32, "0"),
    student_id: "s1",
    received_at: "2026-12-13T00:00:00Z",
    prediction: { request_id: `r${i}`, label: "mars", confidence: 0.9, mock: true, quality: { status: "pass", hint: "ok" }, top3: [] },
    revision: 0, final_label: "mars", accepted: true, decider: "ai", overrides: [], application: null,
  })),
  retention: { capacity: 200, ttl_seconds: 7200 },
}));
routes.set("GET /v1/training/dataset", () => ({ available: true, torch_available: false, defaults: { batch_size: 8 } }));
routes.set("GET /v1/training/runs", () => ({ runs: [] }));
routes.set("GET /v1/training/status", () => {
  trainingStatusCalls++;
  return { state: "idle" };
});

byId.get("token").value = "valid-token-123";
await byId.get("connect-form").dispatch("submit");
await flushMicrotasks();

const afterConnect = {
  trainingPollTimersOnScans: [...activeTimeouts.values()].filter((t) => t.ms === 1500 || t.ms === 6000).length,
  dashboardPollTimers: [...activeTimeouts.values()].filter((t) => t.ms === 3000).length,
  initialTrainingStatusCalls: trainingStatusCalls,
};

doc.hidden = true;
await doc.dispatch("visibilitychange");
scanCount = 2;
const beforeHiddenPollFetches = fetchLog.length;
await fireTimeouts(3000);
const duringHidden = {
  didFetchReviewsWhileHidden: fetchLog.slice(beforeHiddenPollFetches).some((f) => f.url === "/v1/reviews"),
  scanCountDomWhileHidden: byId.get("scan-count").textContent,
  trainingCallsWhileHidden: trainingStatusCalls,
};

doc.hidden = false;
await doc.dispatch("visibilitychange");
await flushMicrotasks();
const afterVisible = {
  scanCountDomAfterVisible: byId.get("scan-count").textContent,
};

await byId.get("tab-training").dispatch("click");
await flushMicrotasks();
const trainingWhileVisibleCalls = trainingStatusCalls;
doc.hidden = true;
await doc.dispatch("visibilitychange");
const trainingTimersWhenHidden = [...activeTimeouts.values()].filter((t) => t.ms === 1500 || t.ms === 6000).length;
await fireTimeouts(6000);
const trainingCallsAfterHiddenTick = trainingStatusCalls;
doc.hidden = false;
await doc.dispatch("visibilitychange");
await flushMicrotasks();
const trainingCallsAfterResume = trainingStatusCalls;

return {
  afterConnect,
  duringHidden,
  afterVisible,
  trainingWhileVisibleCalls,
  trainingTimersWhenHidden,
  trainingCallsAfterHiddenTick,
  trainingCallsAfterResume,
};
""")
    assert result["afterConnect"]["trainingPollTimersOnScans"] == 0
    assert result["afterConnect"]["dashboardPollTimers"] == 1
    assert result["duringHidden"]["didFetchReviewsWhileHidden"] is True
    assert result["duringHidden"]["scanCountDomWhileHidden"] == "0 scans"
    assert result["duringHidden"]["trainingCallsWhileHidden"] == result["afterConnect"]["initialTrainingStatusCalls"]
    assert result["afterVisible"]["scanCountDomAfterVisible"] == "2 scans · 1 player"
    assert result["trainingWhileVisibleCalls"] > result["afterConnect"]["initialTrainingStatusCalls"]
    assert result["trainingTimersWhenHidden"] == 0
    assert result["trainingCallsAfterHiddenTick"] == result["trainingWhileVisibleCalls"]
    assert result["trainingCallsAfterResume"] > result["trainingCallsAfterHiddenTick"]
