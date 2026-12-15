"""Offline dev-only Playwright UI and accessibility smoke suite (T22)."""

from __future__ import annotations

import importlib.util
import threading
from contextlib import contextmanager
from http.client import HTTPConnection

import pytest
from test_http_service import drawing_bytes, running_service

from solaria_classifier.classes import CLASS_IDS
from solaria_classifier.http_service import ScanRuntime, SolariaHTTPServer

playwright_sync = pytest.importorskip("playwright.sync_api")


class _StubRealClassifier:
    """Minimal non-mock classifier stub for offline T25 threshold slider tests."""

    mock = False
    model = "stub-real.onnx"
    classes = tuple(CLASS_IDS)

    def readiness(self) -> dict:
        return {
            "mock": False,
            "run_id": "20261213T120000Z_stub",
            "train_images": 70,
            "test_correct": 12,
            "test_count": 20,
            "test_accuracy": 0.6,
            "ci_low": 0.3866,
            "ci_high": 0.7812,
            "min_unseen_for_ready": 50,
            "tier": "experimental",
            "label": "Experimental",
            "ready": False,
            "teacher_guidance": "Expect to correct many scans.",
        }

    def probabilities(self, _image) -> list[float]:
        probs = [0.02] * len(self.classes)
        probs[0] = 0.52
        probs[1] = 0.30
        return probs


@contextmanager
def _running_real_stub_service():
    runtime = ScanRuntime(_StubRealClassifier(), "test-private-token")
    server = SolariaHTTPServer(runtime, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        runtime.close()
        thread.join(timeout=5)


def _post_scan(server, *, request_id: str, scenario: str = "success", label: str = "saturn", student_id: str = "stu-1"):
    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    try:
        headers = {
            "Authorization": "Bearer test-private-token",
            "X-Request-ID": request_id,
            "X-Solaria-Student-ID": student_id,
            "Content-Type": "image/png",
        }
        if scenario:
            headers["X-Solaria-Scenario"] = scenario
        if label:
            headers["X-Solaria-Label"] = label
        conn.request("POST", "/v1/classify", body=drawing_bytes(), headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


@pytest.fixture(params=["chromium", "firefox"])
def browser_page(request):
    browser_name = request.param
    with playwright_sync.sync_playwright() as pw:
        launcher = getattr(pw, browser_name)
        try:
            browser = launcher.launch(headless=True)
        except playwright_sync.Error as exc:  # pragma: no cover - depends on local browser install
            pytest.skip(f"{browser_name} browser not available: {exc}")
        context = browser.new_context(viewport={"width": 1280, "height": 720})
        page = context.new_page()
        try:
            yield page
        finally:
            context.close()
            browser.close()


def _assert_layout_and_a11y(page, *, check_lesson_fonts: bool = True) -> None:
    overflow = page.evaluate(
        "() => document.documentElement.scrollWidth > window.innerWidth"
    )
    assert not overflow, "Horizontal overflow detected"

    if check_lesson_fonts:
        font_report = page.evaluate(
            """() => {
              const badLesson = [];
              const scanRoot = document.getElementById("workspace-scans");
              if (scanRoot && !scanRoot.hidden) {
                for (const el of scanRoot.querySelectorAll("p, span, label, button, input, select, dt, dd, li, a, h2, h3")) {
                  if (el.offsetParent === null) continue;
                  if (el.closest("details.help")) continue;
                  const text = (el.textContent || "").trim();
                  if (!text && el.tagName !== "INPUT" && el.tagName !== "SELECT") continue;
                  const px = parseFloat(getComputedStyle(el).fontSize);
                  if (px < 16) badLesson.push({ tag: el.tagName, id: el.id, cls: el.className, px });
                }
                for (const row of scanRoot.querySelectorAll(".scan-row, #save-override")) {
                  if (row.offsetParent === null) continue;
                  const px = parseFloat(getComputedStyle(row).fontSize);
                  if (px < 18) badLesson.push({ tag: row.tagName, id: row.id, cls: row.className, px, floor: 18 });
                }
              }
              return badLesson;
            }"""
        )
        assert not font_report, f"Lesson font size below floor: {font_report}"

    a11y_issues = page.evaluate(
        """() => {
          const issues = [];
          for (const el of document.querySelectorAll("button, a, input, select")) {
            if (el.offsetParent === null) continue;
            const rect = el.getBoundingClientRect();
            if (rect.width < 24 || rect.height < 24) {
              issues.push({ kind: "target-size", id: el.id, w: rect.width, h: rect.height });
            }
            const tag = el.tagName;
            if (tag === "BUTTON" || tag === "A") {
              const name = (el.getAttribute("aria-label") || el.textContent || "").trim();
              if (!name) issues.push({ kind: "missing-name", tag, id: el.id });
            } else if ((tag === "INPUT" || tag === "SELECT") && el.id) {
              const hasLabel = Boolean(document.querySelector(`label[for="${el.id}"]`) || el.closest("label") || el.getAttribute("aria-label"));
              if (!hasLabel) issues.push({ kind: "missing-label", tag, id: el.id });
            }
          }
          return issues;
        }"""
    )
    assert not a11y_issues, f"Accessibility control checks failed: {a11y_issues}"


@pytest.mark.parametrize("viewport", [(1920, 1080), (1280, 720), (960, 720)])
def test_playwright_lesson_layout_review_t30_and_csp(browser_page, viewport):
    width, height = viewport
    browser_page.set_viewport_size({"width": width, "height": height})
    csp_errors: list[str] = []
    page_errors: list[str] = []
    browser_page.on("pageerror", lambda err: page_errors.append(str(err)))
    browser_page.on(
        "console",
        lambda msg: csp_errors.append(msg.text)
        if "Content Security Policy" in msg.text or "Content-Security-Policy" in msg.text
        else None,
    )

    with running_service() as server:
        base = f"http://127.0.0.1:{server.server_port}/"
        browser_page.goto(base)

        assert browser_page.locator("#inline-connect-card").is_visible()
        _assert_layout_and_a11y(browser_page, check_lesson_fonts=True)

        browser_page.fill("#token", "test-private-token")
        browser_page.click("#connect")
        browser_page.wait_for_selector("#inline-connect-card", state="hidden")

        # Post a low-confidence scan and verify T30 title/favicon, T7 unknown blank, override, and reject
        status, _ = _post_scan(server, request_id="pw-low-1", scenario="low_confidence", label="saturn")
        assert status == 200

        browser_page.wait_for_function("() => document.title.startsWith('(1) Solaria')")
        favicon_href = browser_page.get_attribute("#favicon", "href")
        assert favicon_href and favicon_href.startswith("data:image/png;base64,")

        # Chime toggle + N shortcut selects waiting scan
        browser_page.click("#chime-toggle")
        assert browser_page.get_attribute("#chime-toggle", "aria-pressed") == "true"
        browser_page.keyboard.press("n")
        assert browser_page.locator("#review-content").is_visible()
        assert browser_page.input_value("#override-label") == ""
        assert browser_page.is_disabled("#save-override")

        _assert_layout_and_a11y(browser_page, check_lesson_fonts=True)

        # Explicit override
        browser_page.select_option("#override-label", "saturn")
        assert browser_page.is_enabled("#save-override")
        browser_page.click("#save-override")
        browser_page.wait_for_function("() => !document.title.startsWith('(1)')")

        # Reject flow hides label wrapper and suppresses dummy label
        browser_page.select_option("#decision", "reject")
        assert browser_page.locator("#override-label-wrap").is_hidden()
        browser_page.click("#save-override")
        browser_page.wait_for_function(
            "() => (document.getElementById('final-result').textContent || '').includes('Rejected')"
        )
        assert "earth" not in browser_page.text_content("#final-result").lower()

        # Reload clears memory-only token and restores inline login
        browser_page.reload()
        assert browser_page.locator("#inline-connect-card").is_visible()
        storage_len = browser_page.evaluate("() => localStorage.length + sessionStorage.length")
        assert storage_len == 0

        # Reconnect, start & stop Demo training, then disconnect
        browser_page.fill("#token", "test-private-token")
        browser_page.click("#connect")
        browser_page.wait_for_selector("#inline-connect-card", state="hidden")
        browser_page.click("#tab-setup")
        browser_page.click("#tab-training")
        browser_page.click("#btn-toggle-settings")
        browser_page.click("#preset-epochs-5")
        assert browser_page.get_attribute("#preset-epochs-5", "aria-pressed") == "true"
        browser_page.click("#train-start-btn")
        browser_page.wait_for_selector("#train-stop-btn:not([disabled])")
        browser_page.click("#train-stop-btn")
        _assert_layout_and_a11y(browser_page, check_lesson_fonts=False)

        browser_page.click("#connection-badge")
        browser_page.click("#disconnect")
        assert browser_page.locator("#inline-connect-card").is_visible()

    assert not csp_errors, f"CSP errors logged: {csp_errors}"
    assert not page_errors, f"Uncaught page errors: {page_errors}"


def test_playwright_t25_threshold_slider_and_optional_axe(browser_page):
    browser_page.set_viewport_size({"width": 1280, "height": 720})
    with _running_real_stub_service() as server:
        browser_page.goto(f"http://127.0.0.1:{server.server_port}/")
        browser_page.fill("#token", "test-private-token")
        browser_page.click("#connect")
        browser_page.wait_for_selector("#inline-connect-card", state="hidden")

        browser_page.click("#tab-setup")
        browser_page.click("#tab-readiness")
        assert browser_page.text_content("#readiness-tier-pill") == "Experimental"

        slider = browser_page.locator("#threshold-slider")
        slider.focus()
        browser_page.keyboard.press("ArrowRight")
        assert browser_page.input_value("#threshold-slider") == "65"
        assert "65 percent" in (browser_page.get_attribute("#threshold-slider", "aria-valuetext") or "")

        browser_page.click("#threshold-apply-btn")
        browser_page.wait_for_function("() => document.getElementById('threshold').textContent === '65%'")
        _assert_layout_and_a11y(browser_page, check_lesson_fonts=False)

        if importlib.util.find_spec("axe_playwright_python") is not None:  # pragma: no cover
            from axe_playwright_python.sync_playwright import Axe

            results = Axe().run(browser_page)
            assert results.violations_count == 0, results.generate_report()
