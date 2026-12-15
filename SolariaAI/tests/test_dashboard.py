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
            "tab-setup",
            "tab-readiness",
            "tab-training",
            "tab-how",
            "workspace-scans",
            "workspace-setup",
            "workspace-readiness",
            "workspace-training",
            "inline-connect-card",
            "chime-toggle",
            "rehearsal-panel",
            "threshold-slider",
            "epoch-presets",
            "how-body-select",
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
        assert "hidden" in parser.attrs_by_id["workspace-setup"]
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
    assert not (web / "tokens.css").read_text(encoding="utf-8").__contains__("Atkinson Hyperlegible")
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
    this.classList = {
      add: (...cls) => {
        const set = new Set(this.className.split(/\s+/).filter(Boolean));
        for (const c of cls) set.add(c);
        this.className = [...set].join(" ");
      },
      remove: (...cls) => {
        const set = new Set(this.className.split(/\s+/).filter(Boolean));
        for (const c of cls) set.delete(c);
        this.className = [...set].join(" ");
      },
      contains: (c) => this.className.split(/\s+/).includes(c),
    };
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
  scrollIntoView() {}
  dispatchEvent(ev) {
    return this.dispatch(ev.type || "submit", ev);
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (n) => {
      for (const c of n.children || []) {
        if (sel === "button" && c.tagName === "BUTTON") out.push(c);
        else if (sel === "[data-waiting-since]" && c.getAttribute && c.getAttribute("data-waiting-since")) out.push(c);
        walk(c);
      }
    };
    walk(this);
    return out;
  }
  getContext() {
    return {
      setTransform() {},
      fillRect() {},
      fillText() {},
      beginPath() {},
      closePath() {},
      rect() {},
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
  else if (id.startsWith("btn-") || id.endsWith("-btn") || id.startsWith("preset-epochs-") || id === "chime-toggle" || id === "connect" || id === "disconnect" || id === "refresh" || id === "connection-badge" || id === "connection-close" || id === "expand-all" || id === "collapse-all" || id === "clear-selection" || id === "save-override" || id === "train-refresh" || id === "scrubber-play" || id.startsWith("tab-") || id.startsWith("view-")) tag = "button";
  byId.set(id, new FakeElement(tag, id));
}
byId.get("decision").value = "approve";
byId.get("train-mode").value = "demo";
byId.get("train-epochs").value = "20";
byId.get("train-warmup").value = "2";
byId.get("train-batch-size").value = "8";
byId.get("train-seed").value = "42";
byId.get("train-backbone").value = "mobilenet_v3_small";
byId.get("train-early-stopping").checked = true;
byId.get("train-early-patience").value = "6";
byId.get("train-pretrained").checked = true;
byId.get("scrubber-follow").checked = true;
byId.get("threshold-slider").value = "60";

const docListeners = new Map();
const doc = {
  hidden: false,
  title: "Solaria · Teacher console",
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
  async dispatch(type, extra = {}) {
    const ev = {
      type,
      key: extra.key || "",
      target: extra.target || doc.documentElement,
      ctrlKey: Boolean(extra.ctrlKey),
      metaKey: Boolean(extra.metaKey),
      altKey: Boolean(extra.altKey),
      preventDefault() {},
      ...extra,
    };
    for (const fn of docListeners.get(type) || []) {
      await fn(ev);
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
  innerWidth: 1920,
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
  Event: class { constructor(type, opts = {}) { this.type = type; this.cancelable = Boolean(opts.cancelable); } },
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

const unknownRow = feedButtons.find((b) => b.className.includes("scan-row") && b.getAttribute("data-reason-code") === "low_confidence");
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
const rejectedRow = feedAfter.find((b) => b.className.includes("scan-row") && b.textContent.includes("Ask to redraw"));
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
    assert "earth" not in result["rejectedRowText"].lower()
    assert "earth" not in result["rejectedDetail"]["finalResult"].lower()
    assert "earth" not in result["rejectedDetail"]["history"].lower()
    assert result["rejectedDetail"]["decision"] == "reject"
    assert result["rejectedDetail"]["wrapHidden"] is True


def test_t17_t25_t30_t16_lesson_console_behaviors():
    result = _run_web_js_harness(r"""
let thresholdUpdates = [];
const healthState = {
  api_version: "api_v1",
  status: "ok",
  model: "runs/classroom/model.onnx",
  mock: false,
  classes: ["earth", "moon", "saturn"],
  threshold: 0.6,
  queue: { in_flight: 0, pending: 0 },
  readiness: {
    tier: "experimental",
    label: "Experimental",
    ready: false,
    test_correct: 12,
    test_count: 20,
    test_accuracy: 0.6,
    ci_low: 0.39,
    ci_high: 0.78,
    min_unseen_for_ready: 50,
    run_id: "20261213T120000Z_abc",
    train_images: 70,
    teacher_guidance: "Expect to correct many scans.",
  },
};
const reviewsState = {
  reviews: [
    {
      scan_id: "a".repeat(32),
      student_id: "stu-1",
      received_at: new Date(Date.now() - 65000).toISOString(),
      prediction: {
        request_id: "req-1",
        label: "unknown",
        confidence: 0.55,
        mock: false,
        reason_code: "CONF_BELOW_THRESHOLD",
        quality: { status: "pass", hint: "Clear drawing" },
        top3: [{ label: "moon", confidence: 0.55 }, { label: "mercury", confidence: 0.4 }],
      },
      revision: 0,
      final_label: "unknown",
      accepted: false,
      decider: "ai",
      overrides: [],
      application: null,
    },
    {
      scan_id: "b".repeat(32),
      student_id: "stu-2",
      received_at: new Date().toISOString(),
      prediction: {
        request_id: "req-2",
        label: "saturn",
        confidence: 0.85,
        mock: false,
        reason_code: null,
        quality: { status: "pass", hint: "Clear drawing" },
        top3: [{ label: "saturn", confidence: 0.85 }],
      },
      revision: 0,
      final_label: "saturn",
      accepted: true,
      decider: "ai",
      overrides: [],
      application: null,
    },
  ],
  retention: { capacity: 200, ttl_seconds: 7200 },
};
routes.set("GET /v1/health", () => healthState);
routes.set("GET /v1/reviews", () => reviewsState);
routes.set("GET /v1/training/dataset", () => ({ available: true, torch_available: false, defaults: { epochs: 20, batch_size: 8 } }));
routes.set("GET /v1/training/runs", () => ({ runs: [] }));
routes.set("GET /v1/training/status", () => ({ state: "idle" }));
routes.set("POST /v1/settings/threshold", (opts) => {
  const body = JSON.parse(opts.body);
  thresholdUpdates.push(body);
  healthState.threshold = body.threshold;
  return healthState;
});

const beforeConnectInlineVisible = !byId.get("inline-connect-card").hidden;
byId.get("token").value = "valid-token-123";
await byId.get("connect-form").dispatch("submit");
await flushMicrotasks();

const afterConnect = {
  inlineHidden: byId.get("inline-connect-card").hidden,
  title: doc.title,
  waitingBadge: byId.get("waiting-count-badge").textContent,
  tierPill: byId.get("readiness-tier-pill").textContent,
  testScore: byId.get("readiness-test-score").textContent,
  chimePressed: byId.get("chime-toggle").getAttribute("aria-pressed"),
};

// T30 chime toggle + N/A/R shortcuts + look-alike cue
await byId.get("chime-toggle").dispatch("click");
const chimeAfterClick = byId.get("chime-toggle").getAttribute("aria-pressed");
await doc.dispatch("keydown", { key: "n", target: doc.documentElement });
const shortcutSelectedStudent = byId.get("review-student").textContent;
await doc.dispatch("keydown", { key: "a", target: doc.documentElement });
const shortcutApproveWarn = byId.get("notice").textContent;
await doc.dispatch("keydown", { key: "r", target: doc.documentElement });
const shortcutRejectDecision = byId.get("decision").value;
await byId.get("tab-setup").dispatch("click");
await byId.get("tab-readiness").dispatch("click");

// T25 threshold slider -> 75% -> Apply
byId.get("threshold-slider").value = "75";
await byId.get("threshold-slider").dispatch("input");
const previewAt75 = byId.get("threshold-preview").textContent;
const valuetextAt75 = byId.get("threshold-slider").getAttribute("aria-valuetext");
await byId.get("threshold-apply-btn").dispatch("click");
await flushMicrotasks();
await flushMicrotasks();

// T16 rehearsal isolated from /v1/classify
await byId.get("tab-scans").dispatch("click");
byId.get("rehearsal-select").value = "blurry_photo";
await byId.get("rehearsal-run-btn").dispatch("click");
const rehearsalBlurry = {
  bannerHidden: byId.get("rehearsal-active-banner").hidden,
  saveDisabled: byId.get("save-override").disabled,
};
byId.get("rehearsal-select").value = "uncertain_lookalike";
await byId.get("rehearsal-run-btn").dispatch("click");
const lookalikeText = byId.get("lookalike-cue").textContent;
byId.get("override-label").value = "moon";
await byId.get("override-label").dispatch("change");
const fetchCountBeforeRehearsalSave = fetchLog.length;
await byId.get("override-form").dispatch("submit");
const fetchCountAfterRehearsalSave = fetchLog.length;
const classifyCalls = fetchLog.filter((f) => f.url.includes("/v1/classify")).length;

return {
  beforeConnectInlineVisible,
  afterConnect,
  chimeAfterClick,
  shortcutSelectedStudent,
  shortcutApproveWarn,
  shortcutRejectDecision,
  previewAt75,
  valuetextAt75,
  thresholdUpdates,
  rehearsalBlurry,
  lookalikeText,
  fetchCountBeforeRehearsalSave,
  fetchCountAfterRehearsalSave,
  classifyCalls,
};
""")
    assert result["beforeConnectInlineVisible"] is True
    assert result["afterConnect"]["inlineHidden"] is True
    assert result["afterConnect"]["title"].startswith("(1) Solaria")
    assert result["afterConnect"]["waitingBadge"] == "1 waiting"
    assert result["afterConnect"]["tierPill"] == "Experimental"
    assert "12 of 20" in result["afterConnect"]["testScore"]
    assert result["afterConnect"]["chimePressed"] == "false"
    assert result["chimeAfterClick"] == "true"
    assert "Player 1" in result["shortcutSelectedStudent"]
    assert "Choose a Solar System body" in result["shortcutApproveWarn"]
    assert result["shortcutRejectDecision"] == "reject"
    assert "At 75%, 1 of your last 2 real scans" in result["previewAt75"]
    assert result["valuetextAt75"] == "75 percent review cutoff"
    assert result["thresholdUpdates"] == [{"threshold": 0.75}]
    assert result["rehearsalBlurry"]["bannerHidden"] is False
    assert result["rehearsalBlurry"]["saveDisabled"] is True
    assert "Look-alike tip:" in result["lookalikeText"]
    assert result["fetchCountAfterRehearsalSave"] == result["fetchCountBeforeRehearsalSave"]
    assert result["classifyCalls"] == 0


def test_t8_t9_t26_training_ui_honesty_and_presets():
    result = _run_web_js_harness(r"""
const sampleThumb = { content_type: "image/png", base64: "iVBORw0KGgo=" };
const sampleRun = {
  run_id: "20261213T120000Z_real1",
  mode: "real",
  state: "completed",
  phase: "completed",
  model_ready: false,
  early_stopped: true,
  stopped_epoch: 35,
  config: { epochs: 50, warmup_epochs: 2, batch_size: 8, backbone: "mobilenet_v3_small", seed: 42, pretrained: true, early_stopping: true, early_stopping_patience: 6 },
  dataset_summary: {
    total_images: 100,
    balance_status: "balanced",
    splits: { train: 70, val: 20, test: 10 },
    per_class: [
      { label: "earth", display_name: "Earth", train: 7, val: 2, test: 1, total: 10 },
      { label: "sun", display_name: "The Sun", train: 7, val: 2, test: 1, total: 10 },
    ],
    how_it_works_samples: [
      {
        sample_id: "s-earth",
        label: "earth",
        display_name: "Earth",
        original_thumb: sampleThumb,
        cleaned_thumb: sampleThumb,
        input_224_thumb: sampleThumb,
        augmented_thumbs: [{ name: "Tilted", caption: "Tilted copy", thumbnail: sampleThumb }],
      },
      {
        sample_id: "s-sun",
        label: "sun",
        display_name: "The Sun",
        original_thumb: sampleThumb,
        cleaned_thumb: sampleThumb,
        input_224_thumb: sampleThumb,
        augmented_thumbs: [{ name: "Zoomed", caption: "Zoomed copy", thumbnail: sampleThumb }],
      },
    ],
  },
  tracked_samples: [
    { sample_id: "s-earth", true_label: "earth", display_name: "Earth", thumbnail: sampleThumb },
    { sample_id: "s-sun", true_label: "sun", display_name: "The Sun", thumbnail: sampleThumb },
  ],
  epochs: Array.from({ length: 35 }, (_, idx) => ({
    epoch: idx + 1,
    phase: idx < 2 ? "warmup" : "fine_tuning",
    train_loss: 1.5 - idx * 0.02,
    val_loss: 1.6 - idx * 0.01,
    train_accuracy: 0.4 + idx * 0.01,
    val_accuracy: 0.5,
    val_macro_f1: 0.48,
    sample_predictions: [
      { sample_id: "s-earth", true_label: "earth", predicted_label: "earth", confidence: 0.82, correct: true, top3: [{ label: "earth", confidence: 0.82 }] },
      { sample_id: "s-sun", true_label: "sun", predicted_label: "sun", confidence: 0.77, correct: true, top3: [{ label: "sun", confidence: 0.77 }] },
    ],
  })),
  best_epoch: 35,
  best_evaluation: {
    classes: ["earth", "sun"],
    confusion_matrix: [[1, 1], [0, 2]],
    coverage_vs_accuracy: [
      { threshold: 0.5, accepted_count: 3, total_count: 4, accepted_fraction: 0.75, accepted_accuracy: 0.667 },
      { threshold: 0.9, accepted_count: 0, total_count: 4, accepted_fraction: 0.0, accepted_accuracy: null },
    ],
    per_class: [
      { label: "earth", display_name: "Earth", support: 2, accuracy: 0.5, precision: 1.0, recall: 0.5, f1: 0.67 },
      { label: "sun", display_name: "The Sun", support: 2, accuracy: 1.0, precision: 0.67, recall: 1.0, f1: 0.8 },
    ],
    total_misclassified: 18,
    misclassified_samples: [],
  },
  test_evaluation: {
    sample_count: 10,
    accuracy: 0.6,
    macro_f1: 0.58,
  },
};
routes.set("GET /v1/health", () => ({
  api_version: "api_v1", status: "ok", model: "mock", mock: false,
  classes: ["earth", "sun"], threshold: 0.6, queue: { in_flight: 0, pending: 0 },
}));
routes.set("GET /v1/reviews", () => ({ reviews: [], retention: { capacity: 200, ttl_seconds: 7200 } }));
routes.set("GET /v1/training/dataset", () => ({
  available: true,
  torch_available: true,
  dataset_source: "local",
  cached_backbones: { mobilenet_v3_small: false },
  cache_warnings: ["Weights for mobilenet_v3_small are not cached offline."],
  defaults: { epochs: 20, warmup_epochs: 2, batch_size: 8, seed: 42, backbone: "mobilenet_v3_small", pretrained: true, early_stopping: true, early_stopping_patience: 6 },
  dataset_summary: sampleRun.dataset_summary,
}));
routes.set("GET /v1/training/runs", () => ({ runs: [{ run_id: sampleRun.run_id, mode: "real", state: "completed", total_epochs: 35, best_val_accuracy: 0.5 }] }));
routes.set("GET /v1/training/status", () => ({ state: "idle" }));
routes.set("GET /v1/training/runs/" + sampleRun.run_id, () => ({ run: sampleRun }));

byId.get("token").value = "valid-token-123";
await byId.get("connect-form").dispatch("submit");
await flushMicrotasks();
await byId.get("tab-setup").dispatch("click");
await byId.get("tab-training").dispatch("click");
await flushMicrotasks();
await flushMicrotasks();

// T26 preset 50 click + scrollable epoch grid (>30 rounds) + Real mode memory warning
byId.get("train-mode").value = "real";
await byId.get("train-mode").dispatch("change");
await byId.get("preset-epochs-50").dispatch("click");
const preset50State = {
  epochsValue: byId.get("train-epochs").value,
  preset50Pressed: byId.get("preset-epochs-50").getAttribute("aria-pressed"),
  preset20Pressed: byId.get("preset-epochs-20").getAttribute("aria-pressed"),
  epochGridClass: byId.get("epoch-grid").className,
  memWarnHidden: byId.get("train-memory-warning").hidden,
  earlyStoppingChecked: byId.get("train-early-stopping").checked,
  earlyPatience: byId.get("train-early-patience").value,
};

// T8 coverage N/A, misclassified total 18, and confusion matrix "Sun" header
await byId.get("view-developer").dispatch("click");
const cmHeadCells = [];
function collectTh(n) {
  if (!n) return;
  if (n.tagName === "TH") cmHeadCells.push(n.textContent);
  for (const c of n.children || []) collectTh(c);
}
collectTh(byId.get("confusion-matrix-table").children[0]);
const devState = {
  coverageText: byId.get("coverage-tbody").textContent,
  misclassifiedCount: byId.get("misclassified-count").textContent,
  cmColHeaders: cmHeadCells,
};

// T9 How It Works body selector
await byId.get("tab-how").dispatch("click");
await flushMicrotasks();
byId.get("how-body-select").value = "s-sun";
await byId.get("how-body-select").dispatch("change");
const howText = byId.get("preprocessing-strip").textContent;
const augText = byId.get("augmentation-showcase").textContent;

return { preset50State, devState, howText, augText };
""")
    assert result["preset50State"]["epochsValue"] == "50"
    assert result["preset50State"]["preset50Pressed"] == "true"
    assert result["preset50State"]["preset20Pressed"] == "false"
    assert "is-scrollable" in result["preset50State"]["epochGridClass"]
    assert result["preset50State"]["memWarnHidden"] is False
    assert result["preset50State"]["earlyStoppingChecked"] is True
    assert result["preset50State"]["earlyPatience"] == "6"
    assert "N/A" in result["devState"]["coverageText"]
    assert "0 of 4" in result["devState"]["coverageText"]
    assert "18" in result["devState"]["misclassifiedCount"]
    assert "Sun" in result["devState"]["cmColHeaders"]
    assert "The " not in result["devState"]["cmColHeaders"]
    assert "The Sun" in result["howText"]
    assert "77%" in result["howText"]
    assert "Zoomed" in result["augText"]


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
