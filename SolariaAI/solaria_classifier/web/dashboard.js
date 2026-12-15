"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const text = (id, value) => {
    const node = el(id);
    if (node) node.textContent = value;
  };
  const isPageHidden = () => Boolean(typeof document !== "undefined" && document.hidden);

  const BODY_NAMES = {
    earth: "Earth",
    moon: "The Moon",
    mercury: "Mercury",
    venus: "Venus",
    mars: "Mars",
    jupiter: "Jupiter",
    saturn: "Saturn",
    uranus: "Uranus",
    neptune: "Neptune",
    sun: "The Sun",
    the_sun: "The Sun",
  };

  const REASON_MESSAGES = {
    CONF_BELOW_THRESHOLD: {
      short: "Needs your review",
      teacher: "The AI was not sure enough which Solar System body this drawing shows.",
      action: "Pick the right Solar System body or ask the student to scan again.",
    },
    low_confidence: {
      short: "Needs your review",
      teacher: "The AI was not sure enough which Solar System body this drawing shows.",
      action: "Pick the right Solar System body or ask the student to scan again.",
    },
    no_drawing_found: {
      short: "No drawing seen",
      teacher: "No drawing was detected on the page in this photo.",
      action: "Place a clear drawing on light paper in view and scan again.",
    },
    too_blurry: {
      short: "Too blurry",
      teacher: "The photo was too blurry for the AI to read.",
      action: "Hold the page and camera steady, wait for focus, and scan again.",
    },
    too_dark: {
      short: "Too dark",
      teacher: "The photo was too dark to see the drawing clearly.",
      action: "Move into brighter light and take the photo again.",
    },
    too_bright: {
      short: "Too bright",
      teacher: "Glare washed out the page in this photo.",
      action: "Tilt the page away from direct light and scan again.",
    },
    low_contrast: {
      short: "Lines too faint",
      teacher: "The drawing lines were too faint against the paper.",
      action: "Draw darker lines on plain light paper and scan again.",
    },
    drawing_too_small: {
      short: "Drawing too small",
      teacher: "The drawing filled too little of the camera frame.",
      action: "Hold the drawing closer so it fills most of the frame and scan again.",
    },
    drawing_off_centre: {
      short: "Off centre",
      teacher: "The drawing was too close to the edge of the frame.",
      action: "Center the drawing inside the camera box and scan again.",
    },
    QUALITY_REJECTED: {
      short: "Unclear photo",
      teacher: "This scan did not pass the photo clarity check or was sent back.",
      action: "Ask the student to retake a bright, steady, centered photo.",
    },
    REVIEW_CONFLICT: {
      short: "Scan changed",
      teacher: "This scan changed while you were reviewing it.",
      action: "Refresh the scan list and open the scan again before saving.",
    },
    NOT_FOUND: {
      short: "Expired or cleared",
      teacher: "That scan or training run is no longer in memory (expired or cleared on restart).",
      action: "Ask the student to submit a fresh scan.",
    },
    UNAUTHORIZED: {
      short: "Wrong password",
      teacher: "The classroom password did not match the running SolariaAI service.",
      action: "Paste the current classroom password and click Connect again.",
    },
    SERVICE_TOKEN_MISSING: {
      short: "Password missing",
      teacher: "Minecraft started without the SolariaAI classroom password file.",
      action: "Start Solaria using Start-Solaria.cmd so Minecraft gets the password.",
    },
    SERVICE_UNAVAILABLE: {
      short: "Service offline",
      teacher: "SolariaAI is not reachable or is shutting down.",
      action: "Check that the SolariaAI window is still running on the teacher PC.",
    },
    MODEL_UNAVAILABLE: {
      short: "No AI model loaded",
      teacher: "No AI model is loaded for live scanning right now.",
      action: "Start SolariaAI in Demo mode or with a trained model.onnx file.",
    },
    QUEUE_FULL: {
      short: "Scanner busy",
      teacher: "Too many drawings arrived at the exact same moment.",
      action: "Wait a few seconds and submit the drawing again.",
    },
    SCAN_TIMEOUT: {
      short: "Timed out",
      teacher: "The scan took too long to finish.",
      action: "Check the teacher PC is not busy and try scanning again.",
    },
    INPUT_INVALID: {
      short: "Invalid input",
      teacher: "The request contained an unsupported image or invalid setting.",
      action: "Check the entered setting or send a PNG or JPEG photo within the size limit.",
    },
    INTERNAL_ERROR: {
      short: "Internal error",
      teacher: "SolariaAI hit an unexpected internal error.",
      action: "Retry once. If it repeats, check System diagnostics or restart.",
    },
    TRAINING_UNAVAILABLE: {
      short: "Training locked",
      teacher: "Real AI training or export is unavailable right now (locked during active scans, missing dataset, or missing packages).",
      action: "Wait until class scans finish, use Demo mode, or check your local setup.",
    },
    TRAINING_ACTIVE: {
      short: "Training running",
      teacher: "A training run is already in progress.",
      action: "Wait for the current run to finish or click Stop Training first.",
    },
    TRAINING_NOT_ACTIVE: {
      short: "Not training",
      teacher: "No training run is currently running to stop.",
      action: "No action needed. Start a new run when ready.",
    },
  };

  let token = "";
  let health = null;
  let records = [];
  let selected = null;
  let rehearsalRecord = null;
  let rehearsalOpen = false;
  let busy = false;
  let generation = 0;
  let timer = null;
  let waitTimer = null;
  let activeTab = "scans";
  let lastRetention = null;
  let dirtyWhileHidden = false;
  let pendingDetailReset = false;
  let pendingStaleNotice = false;
  let thresholdDirty = false;
  let chimeEnabled = false;
  let audioCtx = null;
  let seenWaitingInitialized = false;
  const knownWaitingIds = new Set();

  const playerNumbers = new Map();
  const playerExpanded = new Map();

  const SETUP_SUBTABS = [
    { name: "readiness", tabId: "tab-readiness", panelId: "workspace-readiness" },
    { name: "training", tabId: "tab-training", panelId: "workspace-training" },
    { name: "how", tabId: "tab-how", panelId: "workspace-how" },
  ];

  function bodyLabel(raw) {
    if (!raw || raw === "unknown") return "Uncertain";
    return BODY_NAMES[raw] || raw;
  }

  function reasonInfo(code) {
    if (!code) return null;
    return REASON_MESSAGES[code] || null;
  }

  function plainErrorMessage(code, fallbackMessage) {
    const info = reasonInfo(code);
    if (info) return `${info.teacher} ${info.action}`;
    return fallbackMessage || "Request failed.";
  }

  function notice(message, kind = "") {
    text("notice", message);
    const node = el("notice");
    if (node) node.className = `notice ${kind}`.trim();
  }

  function setTrainingBadge(_info) {
    // Kept as a compatibility no-op so no "Needs attention" badge intrudes on Lesson View.
  }

  function formatElapsed(isoString) {
    const ms = Date.parse(isoString);
    if (!Number.isFinite(ms)) return "";
    const secs = Math.max(0, Math.floor((Date.now() - ms) / 1000));
    if (secs < 60) return `Waiting ${secs}s`;
    const mins = Math.floor(secs / 60);
    const rem = secs % 60;
    return `Waiting ${mins}m ${rem}s`;
  }

  function isWaitingScan(record) {
    const p = record?.prediction;
    if (!p || !p.quality || p.quality.status !== "pass") return false;
    return !record.accepted && record.decider !== "teacher";
  }

  function waitingRecords() {
    return records.filter(isWaitingScan);
  }

  function updateTabTitleAndFavicon() {
    const count = token && health ? waitingRecords().length : 0;
    if (typeof document !== "undefined") {
      document.title = count > 0
        ? `(${count}) Solaria · Teacher console`
        : "Solaria · Teacher console";
    }
    const badge = el("waiting-count-badge");
    if (badge) {
      badge.hidden = count === 0;
      badge.textContent = `${count} waiting`;
    }
    const fav = el("favicon");
    if (!fav || typeof document === "undefined" || typeof document.createElement !== "function") return;
    if (count === 0) {
      fav.href = "data:,";
      return;
    }
    try {
      const canvas = document.createElement("canvas");
      canvas.width = 32;
      canvas.height = 32;
      const ctx = canvas.getContext && canvas.getContext("2d");
      if (!ctx || typeof canvas.toDataURL !== "function") return;
      ctx.fillStyle = "#136B82";
      ctx.fillRect(0, 0, 32, 32);
      ctx.fillStyle = "#F8E8C4";
      ctx.beginPath();
      ctx.arc(16, 16, 13, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#5A3605";
      ctx.font = "bold 16px sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(count > 9 ? "9+" : String(count), 16, 17);
      fav.href = canvas.toDataURL("image/png");
    } catch (_err) {
      // Ignore canvas/dataURL limitations in headless environments
    }
  }

  function unlockAudio() {
    if (typeof window === "undefined") return;
    const AudioCtor = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtor) return;
    if (!audioCtx) {
      try {
        audioCtx = new AudioCtor();
      } catch (_err) {
        audioCtx = null;
      }
    }
    if (audioCtx && audioCtx.state === "suspended" && typeof audioCtx.resume === "function") {
      audioCtx.resume().catch(() => {});
    }
  }

  function closeAudio() {
    if (audioCtx && typeof audioCtx.close === "function") {
      audioCtx.close().catch(() => {});
    }
    audioCtx = null;
  }

  function playWaitingChime() {
    if (!chimeEnabled) return;
    unlockAudio();
    if (!audioCtx || typeof audioCtx.createOscillator !== "function") return;
    try {
      const now = audioCtx.currentTime;
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(523.25, now);
      osc.frequency.setValueAtTime(659.25, now + 0.11);
      gain.gain.setValueAtTime(0.08, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.28);
      osc.connect(gain);
      gain.connect(audioCtx.destination);
      osc.start(now);
      osc.stop(now + 0.29);
    } catch (_err) {
      // Ignore Web Audio errors when blocked or unsupported
    }
  }

  function updateChimeButton() {
    const btn = el("chime-toggle");
    if (!btn) return;
    btn.hidden = !(token && health);
    btn.setAttribute("aria-pressed", String(chimeEnabled));
    btn.textContent = chimeEnabled ? "Chime: On" : "Chime: Off";
  }

  function stopWaitTimer() {
    if (waitTimer) {
      clearInterval(waitTimer);
      waitTimer = null;
    }
  }

  function refreshWaitingTimersDom() {
    if (isPageHidden() || !token || !health) return;
    const feed = el("review-feed");
    if (feed && typeof feed.querySelectorAll === "function") {
      for (const node of feed.querySelectorAll("[data-waiting-since]")) {
        const ts = node.getAttribute("data-waiting-since");
        if (ts) node.textContent = formatElapsed(ts);
      }
    }
    if (selected && !selected.is_rehearsal && isWaitingScan(selected)) {
      const playerText = studentHeadingText(selected);
      const elapsed = formatElapsed(selected.received_at);
      text("review-student", elapsed ? `${playerText} · ${elapsed}` : playerText);
    }
  }

  function syncWaitTimer() {
    const hasWaiting = Boolean(token && health && waitingRecords().length > 0);
    if (!hasWaiting || isPageHidden()) {
      stopWaitTimer();
      return;
    }
    if (!waitTimer) {
      waitTimer = setInterval(refreshWaitingTimersDom, 1000);
    }
  }

  let ignoreOutsideClick = false;

  function isPopoverOpen() {
    return !el("connection-popover").hidden;
  }

  function openConnectionPopover() {
    if (!(token && health)) {
      setActiveTab("scans");
      const tokenEl = el("token");
      if (tokenEl) tokenEl.focus();
      return;
    }
    ignoreOutsideClick = true;
    setTimeout(() => { ignoreOutsideClick = false; }, 0);
    el("connection-popover").hidden = false;
    el("connection-badge").setAttribute("aria-expanded", "true");
    el("connection-close").focus();
  }

  function closeConnectionPopover(restoreFocus = true) {
    if (!isPopoverOpen()) return;
    el("connection-popover").hidden = true;
    el("connection-badge").setAttribute("aria-expanded", "false");
    if (restoreFocus) {
      el("connection-badge").focus();
    }
  }

  function setActiveTab(tabName) {
    const isSetupSubtab = SETUP_SUBTABS.some((t) => t.name === tabName);
    const showSetup = tabName === "setup" || isSetupSubtab;
    const subName = isSetupSubtab ? tabName : "readiness";
    activeTab = showSetup ? subName : "scans";

    el("tab-scans").setAttribute("aria-selected", String(!showSetup));
    el("tab-scans").setAttribute("tabindex", !showSetup ? "0" : "-1");
    el("tab-setup").setAttribute("aria-selected", String(showSetup));
    el("tab-setup").setAttribute("tabindex", showSetup ? "0" : "-1");
    el("workspace-scans").hidden = showSetup;
    el("workspace-setup").hidden = !showSetup;

    for (const sub of SETUP_SUBTABS) {
      const selectedSub = showSetup && sub.name === subName;
      const tabEl = el(sub.tabId);
      if (tabEl) {
        tabEl.setAttribute("aria-selected", String(selectedSub));
        tabEl.setAttribute("tabindex", selectedSub ? "0" : "-1");
      }
      const panelEl = el(sub.panelId);
      if (panelEl) panelEl.hidden = !selectedSub;
    }

    if (window.SolariaTraining && typeof window.SolariaTraining.onTabChange === "function") {
      window.SolariaTraining.onTabChange(activeTab);
    }
  }

  function controls() {
    const connected = Boolean(token && health);
    const hasScans = connected && records.length > 0;
    const activeRecord = selected || rehearsalRecord;
    const isRehearsal = Boolean(activeRecord && activeRecord.is_rehearsal);
    const isReject = el("decision").value === "reject";
    const hasLabelChoice = Boolean(el("override-label").value);
    const hostLabel = window.location.host || window.location.origin;
    const isDemo = Boolean(health && health.mock);

    el("inline-connect-card").hidden = connected;
    el("token").disabled = busy || connected;
    el("token-field-wrap").hidden = connected;
    el("connect").disabled = busy;
    el("connect").hidden = connected;
    el("disconnect").disabled = !token;
    el("disconnect").hidden = !connected;
    el("refresh").disabled = busy || !connected;
    el("expand-all").disabled = busy || !hasScans;
    el("collapse-all").disabled = busy || !hasScans;
    el("clear-selection").disabled = busy || !activeRecord;
    el("rehearsal-toggle-btn").hidden = !connected;
    el("rehearsal-toggle-btn").setAttribute("aria-expanded", String(rehearsalOpen));
    el("rehearsal-panel").hidden = !connected || (!rehearsalOpen && records.length > 0);
    el("rehearsal-clear-btn").hidden = !rehearsalRecord;
    el("override-label-wrap").hidden = isReject;
    el("override-label").disabled = busy || (!connected && !isRehearsal) || !activeRecord || isReject;
    el("override-label").required = !isReject;
    const qualityPass = Boolean(activeRecord && activeRecord.prediction && activeRecord.prediction.quality.status === "pass");
    const revOk = Boolean(activeRecord && activeRecord.revision < 20);
    el("save-override").disabled = busy || (!connected && !isRehearsal) || !activeRecord || !qualityPass || !revOk || (!isReject && !hasLabelChoice);

    text("connection-badge-text", connected ? `Connected · ${hostLabel}` : "Not connected");
    el("connection-badge").className = `connection-btn${connected ? " is-connected" : ""}`;
    updateChimeButton();

    // T25 threshold controls
    el("threshold-slider").disabled = busy || !connected || isDemo;
    el("threshold-apply-btn").disabled = busy || !connected || isDemo;
    el("threshold-reset-btn").disabled = busy || !connected || isDemo;
    el("threshold-demo-note").hidden = !connected || !isDemo;
    el("threshold-lesson-warning").hidden = !connected || isDemo || records.length === 0;
    el("diagnostics-refresh-btn").disabled = busy || !connected;
    el("btn-export-run").disabled = busy || !connected || !(window.SolariaTraining && window.SolariaTraining.canExportSelectedRun && window.SolariaTraining.canExportSelectedRun());
  }

  function buildPlayerGroups() {
    const groupsByKey = new Map();
    for (const record of records) {
      const rawId = record.student_id || "";
      const key = rawId || "__unidentified__";
      let group = groupsByKey.get(key);
      if (!group) {
        if (rawId && !playerNumbers.has(key)) playerNumbers.set(key, playerNumbers.size + 1);
        group = {
          key,
          label: rawId ? `Player ${playerNumbers.get(key)}` : "Unidentified student",
          scans: [],
        };
        groupsByKey.set(key, group);
      }
      group.scans.push(record);
    }
    const groups = Array.from(groupsByKey.values());
    groups.sort((a, b) => {
      const aWait = a.scans.some(isWaitingScan) ? 0 : 1;
      const bWait = b.scans.some(isWaitingScan) ? 0 : 1;
      return aWait - bWait;
    });
    return groups;
  }

  function studentHeadingText(record) {
    const rawId = record.student_id || "";
    const playerLabel = rawId && playerNumbers.has(rawId)
      ? `Player ${playerNumbers.get(rawId)}`
      : (record.is_rehearsal ? "Rehearsal student" : "Unidentified student");
    const timeStr = record.received_at ? new Date(record.received_at).toLocaleTimeString() : "";
    return timeStr ? `${playerLabel} · ${timeStr}` : playerLabel;
  }

  function plainApplicationText(record) {
    if (!record.application) {
      return record.revision > 0
        ? "Waiting for Minecraft to pick up your decision."
        : "No teacher change sent yet.";
    }
    const status = record.application.status;
    if (status === "waiting_student") return "Sent to Minecraft, waiting for student";
    if (status === "ready") return "Both confirmed, student can travel";
    if (status === "rejected") return "Student asked to scan again";
    return "Minecraft status updated";
  }

  function statusForScan(record) {
    const p = record.prediction;
    if (p.quality && p.quality.status !== "pass") {
      const info = reasonInfo(p.reason_code);
      return {
        tone: "err",
        text: info ? `Unclear photo · ${info.short}` : "Unclear photo · retake needed",
      };
    }
    if (!record.accepted && record.decider === "teacher") {
      return { tone: "err", text: "Ask to redraw" };
    }
    if (!record.accepted) {
      return { tone: "warn", text: "Needs your review" };
    }
    if (record.application && record.application.status === "ready") {
      return { tone: "ok", text: "Both confirmed, can travel" };
    }
    if (record.application && record.application.status === "waiting_student") {
      return { tone: "info", text: "Waiting for student" };
    }
    if (record.decider === "teacher") {
      return { tone: "info", text: "Approved by teacher" };
    }
    return { tone: "ok", text: "Accepted automatically" };
  }

  function lookalikeCueFor(record) {
    const p = record?.prediction;
    if (!p || !p.quality || p.quality.status !== "pass") return "";
    const top3 = Array.isArray(p.top3) ? p.top3 : [];
    const margin = top3.length >= 2 ? (top3[0].confidence - top3[1].confidence) : 1;
    const isUncertain = p.label === "unknown" || !record.accepted || margin <= 0.25;
    if (!isUncertain || top3.length < 2) return "";
    const pair = new Set([top3[0].label, top3[1].label]);
    if (pair.has("moon") && pair.has("mercury")) {
      return "Look-alike tip: Ask whether this orbits Earth with Moon phases (The Moon) or is the small rocky planet nearest the Sun (Mercury).";
    }
    if (pair.has("uranus") && pair.has("neptune")) {
      return "Look-alike tip: Ask whether it is tilted sideways with vertical rings (Uranus) or deep blue with dark storms (Neptune).";
    }
    if (pair.has("jupiter") && pair.has("saturn")) {
      return "Look-alike tip: Ask whether it shows thick bands with the Great Red Spot (Jupiter) or wide rings with a dark gap (Saturn).";
    }
    if ((pair.has("venus") || pair.has("mars") || pair.has("sun") || pair.has("the_sun")) && pair.size >= 2) {
      return "Look-alike tip: Ask whether it has outer corona rays (The Sun), pale swirling clouds (Venus), or rusty red shading with polar caps (Mars).";
    }
    if (pair.has("earth") && (pair.has("uranus") || pair.has("neptune"))) {
      return "Look-alike tip: Ask whether green and brown continents are drawn (Earth) or an outer blue ice giant (Uranus or Neptune).";
    }
    return "";
  }

  function resetReviewPaneDom() {
    el("review-mock-warning").hidden = true;
    el("rehearsal-active-banner").hidden = true;
    el("lookalike-cue").hidden = true;
    el("lookalike-cue").textContent = "";
    el("thumbnail").hidden = true;
    el("thumbnail").removeAttribute("src");
    el("override-note").value = "";
    el("top3").replaceChildren();
    el("history").replaceChildren();
    el("history").className = "well";
    for (const id of ["review-student", "ai-result", "quality", "final-result", "quality-hint", "application-status"]) text(id, "");
    el("quality-hint").className = "quality-hint";
  }

  function disconnect() {
    generation++;
    clearTimeout(timer);
    stopWaitTimer();
    closeAudio();
    chimeEnabled = false;
    seenWaitingInitialized = false;
    knownWaitingIds.clear();
    token = "";
    health = null;
    records = [];
    selected = null;
    rehearsalRecord = null;
    rehearsalOpen = false;
    lastRetention = null;
    dirtyWhileHidden = false;
    pendingDetailReset = false;
    pendingStaleNotice = false;
    thresholdDirty = false;
    playerNumbers.clear();
    playerExpanded.clear();
    el("token").value = "";
    el("override-label").replaceChildren();
    el("review-feed").replaceChildren();
    resetReviewPaneDom();
    el("decision").value = "approve";
    el("review-empty").hidden = false;
    el("review-content").hidden = true;
    el("mock-warning").hidden = true;
    el("readiness-mock-warning").hidden = true;
    el("readiness-mock-warning").textContent = "";
    text("mode", "Not connected");
    for (const id of ["model", "threshold", "queue", "readiness-test-score", "readiness-ci", "readiness-run-id", "readiness-train-count"]) text(id, "—");
    text("readiness-tier-pill", "Not connected");
    el("readiness-tier-pill").className = "verdict-pill is-neutral";
    text("readiness-guidance", "Connect to inspect whether the active scanner is ready for class.");
    el("classes").replaceChildren(document.createTextNode("Connect to load supported Solar System bodies."));
    el("export-result-banner").hidden = true;
    el("export-result-banner").textContent = "";
    el("threshold-slider").value = "60";
    text("threshold-value-readout", "60% (Balanced default)");
    text("threshold-preview", "Connect to preview how many real scans would need your review.");
    text("scan-count", "0 scans");
    text("feed-empty", "Connect above to monitor scans. No student results are made up here.");
    el("feed-empty").hidden = false;
    el("rehearsal-status").hidden = true;
    closeConnectionPopover(false);
    updateTabTitleAndFavicon();
    if (window.SolariaTraining && typeof window.SolariaTraining.onDisconnect === "function") {
      window.SolariaTraining.onDisconnect();
    }
    controls();
  }

  async function api(path, options = {}) {
    const session = generation;
    const abort = new AbortController();
    const timeout = setTimeout(() => abort.abort(), 20000);
    try {
      let response;
      try {
        response = await fetch(path, {
          ...options,
          headers: { ...options.headers, Authorization: `Bearer ${token}` },
          credentials: "omit",
          cache: "no-store",
          redirect: "error",
          signal: abort.signal,
        });
      } catch (err) {
        if (err && err.name === "AbortError") throw err;
        const hostLabel = window.location.host || window.location.origin;
        throw new Error(`Can't reach the service at ${hostLabel}. Check that it is running, then press Connect.`);
      }
      const payload = await response.json();
      if (session !== generation) throw new Error("Connection changed; reconnect to refresh.");
      if (response.status === 401) disconnect();
      if (!response.ok) throw new Error(plainErrorMessage(payload.reason_code, payload.message));
      return payload;
    } finally {
      clearTimeout(timeout);
    }
  }

  function renderDetail(record, reset = false) {
    if (record && record.is_rehearsal) {
      selected = null;
      rehearsalRecord = record;
    } else {
      selected = record;
      if (record) rehearsalRecord = null;
    }
    const activeRecord = selected || rehearsalRecord;
    el("review-empty").hidden = Boolean(activeRecord);
    el("review-content").hidden = !activeRecord;
    if (!activeRecord) {
      resetReviewPaneDom();
      controls();
      return;
    }

    const p = activeRecord.prediction;
    const isRehearsal = Boolean(activeRecord.is_rehearsal);
    el("rehearsal-active-banner").hidden = !isRehearsal;
    el("review-mock-warning").hidden = !p.mock;

    const baseHeading = studentHeadingText(activeRecord);
    const waitStr = !isRehearsal && isWaitingScan(activeRecord) ? formatElapsed(activeRecord.received_at) : "";
    text("review-student", waitStr ? `${baseHeading} · ${waitStr}` : baseHeading);

    const topGuessName = Array.isArray(p.top3) && p.top3.length ? bodyLabel(p.top3[0].label) : "";
    const matchPct = `${(p.confidence * 100).toFixed(0)}% match`;
    if (p.label === "unknown") {
      text("ai-result", topGuessName ? `Uncertain (closest guess: ${topGuessName}, ${matchPct})` : `Uncertain (${matchPct})`);
    } else {
      text("ai-result", `${bodyLabel(p.label)} · ${matchPct}`);
    }

    const rInfo = reasonInfo(p.reason_code);
    if (p.quality.status === "pass") {
      text("quality", rInfo ? `Clear photo · ${rInfo.short}` : "Clear photo");
      text("quality-hint", rInfo ? rInfo.action : p.quality.hint);
      el("quality-hint").className = "quality-hint";
    } else {
      text("quality", rInfo ? `Retake needed · ${rInfo.short}` : "Retake needed");
      text("quality-hint", rInfo ? `${rInfo.teacher} ${rInfo.action}` : p.quality.hint);
      el("quality-hint").className = "quality-hint is-fail";
    }

    const isTeacherRejected = !activeRecord.accepted && activeRecord.decider === "teacher";
    if (p.quality.status !== "pass") {
      text("final-result", "Needs clearer photo (not accepted)");
    } else if (isTeacherRejected) {
      text("final-result", "Rejected (student asked to redraw)");
    } else if (!activeRecord.accepted) {
      text("final-result", "Waiting for your review");
    } else {
      text("final-result", `${bodyLabel(activeRecord.final_label)} · Approved`);
    }

    const cue = lookalikeCueFor(activeRecord);
    el("lookalike-cue").hidden = !cue;
    text("lookalike-cue", cue);

    el("thumbnail").hidden = !p.thumbnail;
    el("thumbnail").removeAttribute("src");
    if (p.thumbnail && p.thumbnail.content_type === "image/png") {
      el("thumbnail").src = `data:image/png;base64,${p.thumbnail.base64}`;
    }

    el("top3").replaceChildren(...(p.top3 || []).map((prediction) => {
      const item = document.createElement("li");
      const nameSpan = document.createElement("span");
      nameSpan.textContent = bodyLabel(prediction.label);
      const confSpan = document.createElement("span");
      confSpan.textContent = `${(prediction.confidence * 100).toFixed(0)}% match`;
      item.append(nameSpan, confSpan);
      return item;
    }));

    if (reset) {
      el("override-note").value = "";
      const classes = health && Array.isArray(health.classes) ? health.classes : Object.keys(BODY_NAMES);
      const hasValidClass = classes.includes(activeRecord.final_label);
      el("override-label").value = (hasValidClass && !isTeacherRejected) ? activeRecord.final_label : "";
      el("decision").value = isTeacherRejected ? "reject" : "approve";
    }

    text("application-status", isRehearsal ? "Rehearsal only: not sent to Minecraft." : plainApplicationText(activeRecord));

    if (!activeRecord.overrides || activeRecord.overrides.length === 0) {
      el("history").className = "well empty-history";
      const emptyItem = document.createElement("li");
      emptyItem.textContent = "No teacher decisions saved yet.";
      el("history").replaceChildren(emptyItem);
    } else {
      el("history").className = "well";
      el("history").replaceChildren(...activeRecord.overrides.map((entry) => {
        const item = document.createElement("li");
        const decisionLabel = entry.accepted === false ? "Asked student to redraw" : bodyLabel(entry.label);
        item.textContent = `${new Date(entry.at).toLocaleString()} · ${decisionLabel} · ${entry.note || "No note"}`;
        return item;
      }));
    }
    controls();
  }

  function createScanRow(record) {
    const p = record.prediction;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "scan-row secondary";
    button.setAttribute("data-scan-id", record.scan_id);
    if (p.reason_code) button.setAttribute("data-reason-code", p.reason_code);
    button.setAttribute("aria-pressed", String(selected?.scan_id === record.scan_id));

    const topRow = document.createElement("div");
    topRow.className = "scan-row-top";

    const titleWrap = document.createElement("span");
    titleWrap.className = "scan-title";
    const labelSpan = document.createElement("span");
    const isTeacherRejected = !record.accepted && record.decider === "teacher";
    if (p.label === "unknown" && record.accepted && record.final_label && record.final_label !== p.label) {
      labelSpan.textContent = `${bodyLabel(record.final_label)} (teacher picked)`;
    } else if (p.label === "unknown") {
      const topGuess = Array.isArray(p.top3) && p.top3.length ? bodyLabel(p.top3[0].label) : "";
      labelSpan.textContent = topGuess ? `Uncertain (guess: ${topGuess})` : "Uncertain drawing";
    } else {
      labelSpan.textContent = bodyLabel(p.label);
    }

    const confSpan = document.createElement("span");
    confSpan.className = "scan-conf";
    confSpan.textContent = `(${(p.confidence * 100).toFixed(0)}% match)`;
    titleWrap.append(labelSpan, confSpan);

    const timeSpan = document.createElement("span");
    timeSpan.className = "scan-time";
    if (isWaitingScan(record)) {
      timeSpan.setAttribute("data-waiting-since", record.received_at);
      timeSpan.textContent = formatElapsed(record.received_at);
    } else {
      timeSpan.textContent = new Date(record.received_at).toLocaleTimeString();
    }
    topRow.append(titleWrap, timeSpan);

    const subRow = document.createElement("div");
    subRow.className = "scan-row-sub";
    const effSpan = document.createElement("span");
    if (isTeacherRejected) {
      effSpan.textContent = "Asked to redraw";
    } else if (p.quality && p.quality.status !== "pass") {
      effSpan.textContent = "Photo retake needed";
    } else if (!record.accepted) {
      effSpan.textContent = "Waiting for your review";
    } else {
      effSpan.textContent = bodyLabel(record.final_label);
    }

    const statusInfo = statusForScan(record);
    const statusTag = document.createElement("span");
    statusTag.className = `status-tag ${statusInfo.tone}`;
    statusTag.textContent = statusInfo.text;
    subRow.append(effSpan, statusTag);

    button.append(topRow, subRow);
    button.addEventListener("click", () => {
      if (!busy) {
        renderDetail(record, true);
        renderFeed();
        if (typeof window !== "undefined" && window.innerWidth <= 960) {
          const panel = el("review-panel");
          if (panel && typeof panel.scrollIntoView === "function") panel.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      }
    });
    return button;
  }

  function renderFeed() {
    const feed = el("review-feed");
    const activeScanId = typeof document !== "undefined" && document.activeElement && feed.contains(document.activeElement)
      ? document.activeElement.getAttribute("data-scan-id")
      : null;
    const activePlayerKey = typeof document !== "undefined" && document.activeElement && feed.contains(document.activeElement)
      ? document.activeElement.getAttribute("data-player-key")
      : null;

    const groups = buildPlayerGroups();
    text("scan-count", records.length === 0
      ? "0 scans"
      : `${records.length} ${records.length === 1 ? "scan" : "scans"} · ${groups.length} ${groups.length === 1 ? "player" : "players"}`);
    el("feed-empty").hidden = records.length > 0;
    text("feed-empty", token && health
      ? "Waiting for student scans from Minecraft. Approved scans unlock Build travel once both student and teacher confirm."
      : "Connect above to monitor scans. No student results are made up here.");

    groups.forEach((group, idx) => {
      if (!playerExpanded.has(group.key)) {
        const hasSelected = Boolean(selected && group.scans.some((scan) => scan.scan_id === selected.scan_id));
        const hasWait = group.scans.some(isWaitingScan);
        playerExpanded.set(group.key, groups.length <= 4 || idx === 0 || hasSelected || hasWait);
      }
    });

    feed.replaceChildren(...groups.map((group) => {
      const expanded = Boolean(playerExpanded.get(group.key));
      const container = document.createElement("div");
      container.className = "player-group";

      const headerBtn = document.createElement("button");
      headerBtn.type = "button";
      headerBtn.className = "player-toggle";
      headerBtn.setAttribute("data-player-key", group.key);
      headerBtn.setAttribute("aria-expanded", String(expanded));

      const leftSpan = document.createElement("span");
      leftSpan.className = "player-toggle-left";
      const chevron = document.createElement("span");
      chevron.className = "chevron";
      chevron.setAttribute("aria-hidden", "true");
      chevron.textContent = "\u25be";
      const nameSpan = document.createElement("span");
      nameSpan.textContent = group.label;
      leftSpan.append(chevron, nameSpan);

      const countPill = document.createElement("span");
      countPill.className = "player-count-pill";
      countPill.textContent = `${group.scans.length} ${group.scans.length === 1 ? "scan" : "scans"}`;

      headerBtn.append(leftSpan, countPill);
      headerBtn.addEventListener("click", () => {
        playerExpanded.set(group.key, !expanded);
        renderFeed();
      });

      container.append(headerBtn);
      if (expanded) {
        const scanList = document.createElement("div");
        scanList.className = "player-scans";
        scanList.append(...group.scans.map(createScanRow));
        container.append(scanList);
      }
      return container;
    }));

    if ((activeScanId || activePlayerKey) && typeof feed.querySelectorAll === "function") {
      const candidates = feed.querySelectorAll("button");
      for (const btn of candidates) {
        if ((activeScanId && btn.getAttribute("data-scan-id") === activeScanId) ||
            (activePlayerKey && btn.getAttribute("data-player-key") === activePlayerKey)) {
          btn.focus();
          break;
        }
      }
    }
  }

  function syncOverrideLabelOptions(classesList) {
    const select = el("override-label");
    if (!select) return;
    if (select.options.length > 1) return;
    const classes = Array.isArray(classesList) && classesList.length
      ? classesList
      : ["earth", "jupiter", "mars", "mercury", "moon", "neptune", "saturn", "sun", "uranus", "venus"];
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.disabled = true;
    placeholder.textContent = "Choose a Solar System body...";
    select.replaceChildren(
      placeholder,
      ...classes.map((label) => {
        const option = document.createElement("option");
        option.value = label;
        option.textContent = bodyLabel(label);
        return option;
      })
    );
  }

  function updateThresholdPreview() {
    const slider = el("threshold-slider");
    const pct = Math.max(30, Math.min(90, parseInt(slider.value, 10) || 60));
    const cutoff = pct / 100;
    const readout = pct === 60 ? "60% (Balanced default)" : `${pct}%`;
    text("threshold-value-readout", readout);
    slider.setAttribute("aria-valuetext", `${pct} percent review cutoff${pct === 60 ? ", balanced default" : ""}`);

    if (!token || !health) {
      text("threshold-preview", "Connect to preview how many real scans would need your review.");
      return;
    }
    if (health.mock) {
      text("threshold-preview", "Live preview is off in Demo mode because demo scans are pretend results.");
      return;
    }
    const realScans = records.filter((r) => !r.prediction?.mock && r.prediction?.quality?.status === "pass");
    const total = realScans.length;
    if (total === 0) {
      text("threshold-preview", "No real student scans in memory yet. Preview will appear once students scan drawings.");
      return;
    }
    const needReview = realScans.filter((r) => Number(r.prediction.confidence || 0) < cutoff).length;
    const smallNote = total < 15 ? ` (Small sample of ${total} scans, treat as a rough guide.)` : "";
    text("threshold-preview", `At ${pct}%, ${needReview} of your last ${total} real scans would need your review.${smallNote}`);
  }

  function renderReadinessCard() {
    if (!health) return;
    const r = health.readiness || null;
    const pill = el("readiness-tier-pill");
    if (r) {
      text("readiness-tier-pill", r.label || "Not ready");
      const cls = r.tier === "ready" ? "is-ok" : (r.tier === "experimental" ? "is-warn" : "is-err");
      if (pill) pill.className = `verdict-pill ${cls}`;
      text("readiness-guidance", r.teacher_guidance || "Review every scan carefully.");
      if (r.test_count != null && r.test_correct != null && r.test_accuracy != null) {
        text("readiness-test-score", `${r.test_correct} of ${r.test_count} (${Math.round(r.test_accuracy * 100)}%)`);
      } else {
        text("readiness-test-score", "Not tested yet");
      }
      if (r.ci_low != null && r.ci_high != null) {
        const minNote = r.test_count < (r.min_unseen_for_ready || 50) ? ` (need ${r.min_unseen_for_ready || 50} unseen drawings to be sure)` : "";
        text("readiness-ci", `${Math.round(r.ci_low * 100)}% to ${Math.round(r.ci_high * 100)}%${minNote}`);
      } else {
        text("readiness-ci", "Not enough test drawings yet");
      }
      text("readiness-run-id", r.run_id || "Not linked to a training run");
      text("readiness-train-count", r.train_images != null ? `${r.train_images} drawings` : "Unknown");
    } else {
      text("readiness-tier-pill", health.mock ? "Not ready" : "Unknown");
      if (pill) pill.className = "verdict-pill is-warn";
      text("readiness-guidance", "Use Demo mode or review every scan yourself.");
    }

    if (health.mock) {
      el("readiness-mock-warning").hidden = false;
      text("readiness-mock-warning", "Demo mode: Synthetic result, not real recognition.");
    } else {
      el("readiness-mock-warning").hidden = true;
      text("readiness-mock-warning", "");
    }
  }

  function applyHealthAndFeedToDom() {
    if (!health) return;
    text("mode", health.mock ? "Demo mode (pretend results)" : "Live AI");
    text("model", health.model);
    text("threshold", `${(health.threshold * 100).toFixed(0)}%`);
    text("queue", `${health.queue.in_flight} / ${health.queue.pending}`);
    const classesLabel = document.createElement("span");
    classesLabel.className = "classes-label";
    classesLabel.textContent = "Bodies:";
    const classChips = health.classes.map((cls) => {
      const chip = document.createElement("span");
      chip.className = "class-chip";
      chip.textContent = bodyLabel(cls);
      return chip;
    });
    el("classes").replaceChildren(classesLabel, ...classChips);
    el("mock-warning").hidden = !health.mock;
    syncOverrideLabelOptions(health.classes);
    if (lastRetention) {
      text("retention", `Live updates active behind Minecraft · keeps newest ${lastRetention.capacity} scans (${Math.round(lastRetention.ttl_seconds / 3600)}h memory limit)`);
    }

    if (!thresholdDirty) {
      const serverPct = Math.round((health.threshold || 0.6) * 100);
      const clamped = Math.max(30, Math.min(90, Math.round(serverPct / 5) * 5));
      el("threshold-slider").value = String(clamped);
    }
    updateThresholdPreview();
    renderReadinessCard();

    if (pendingDetailReset) {
      pendingDetailReset = false;
      renderDetail(null);
    } else if (selected) {
      text("application-status", plainApplicationText(selected));
    }
    if (pendingStaleNotice) {
      pendingStaleNotice = false;
      notice("This scan changed in another window. Select its row again before saving.", "warning");
    }
    renderFeed();
    syncWaitTimer();
    controls();
  }

  function processWaitingNotifications() {
    const waiting = waitingRecords();
    const currentIds = new Set(waiting.map((r) => r.scan_id));
    if (!seenWaitingInitialized) {
      seenWaitingInitialized = true;
      for (const id of currentIds) knownWaitingIds.add(id);
    } else {
      let hasNewWaiting = false;
      for (const id of currentIds) {
        if (!knownWaitingIds.has(id)) {
          hasNewWaiting = true;
          knownWaitingIds.add(id);
        }
      }
      for (const id of Array.from(knownWaitingIds)) {
        if (!currentIds.has(id)) knownWaitingIds.delete(id);
      }
      if (hasNewWaiting) playWaitingChime();
    }
    updateTabTitleAndFavicon();
  }

  async function refresh() {
    const nextHealth = await api("/v1/health");
    const feed = await api("/v1/reviews");
    health = nextHealth;
    records = feed.reviews;
    lastRetention = feed.retention;
    if (selected) {
      const next = records.find((record) => record.scan_id === selected.scan_id);
      if (next && next.revision === selected.revision) {
        selected = next;
      } else if (!next) {
        selected = null;
        pendingDetailReset = true;
      } else if (next.revision !== selected.revision) {
        pendingStaleNotice = true;
      }
    }
    processWaitingNotifications();
    if (isPageHidden()) {
      dirtyWhileHidden = true;
      return;
    }
    dirtyWhileHidden = false;
    applyHealthAndFeedToDom();
  }

  function schedule() {
    clearTimeout(timer);
    if (token && health) timer = setTimeout(() => action(refresh), 3000);
  }

  async function action(fn) {
    if (busy) return;
    busy = true;
    clearTimeout(timer);
    controls();
    try {
      await fn();
    } catch (error) {
      notice(error.name === "AbortError" ? "Service timed out. Please retry." : error.message, "error");
    } finally {
      busy = false;
      controls();
      schedule();
    }
  }

  // T16 Rehearsal fixtures (client-side only, never calls the live scan upload endpoint)
  function createRehearsalThumb(kind) {
    if (typeof document === "undefined" || typeof document.createElement !== "function") return null;
    try {
      const canvas = document.createElement("canvas");
      canvas.width = 160;
      canvas.height = 160;
      const ctx = canvas.getContext && canvas.getContext("2d");
      if (!ctx || typeof canvas.toDataURL !== "function") return null;
      ctx.fillStyle = "#F7F8FC";
      ctx.fillRect(0, 0, 160, 160);
      if (kind === "clear_saturn") {
        ctx.strokeStyle = "#9A6B16";
        ctx.lineWidth = 6;
        ctx.beginPath();
        ctx.ellipse(80, 80, 58, 20, -0.35, 0, Math.PI * 2);
        ctx.stroke();
        ctx.fillStyle = "#D4A441";
        ctx.beginPath();
        ctx.arc(80, 80, 28, 0, Math.PI * 2);
        ctx.fill();
      } else if (kind === "uncertain_lookalike") {
        ctx.fillStyle = "#8B92A8";
        ctx.beginPath();
        ctx.arc(80, 80, 36, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = "#5A6275";
        ctx.beginPath();
        ctx.arc(68, 72, 6, 0, Math.PI * 2);
        ctx.arc(92, 90, 8, 0, Math.PI * 2);
        ctx.fill();
      } else if (kind === "blurry_photo") {
        ctx.fillStyle = "rgba(90, 98, 117, 0.35)";
        ctx.beginPath();
        ctx.arc(82, 82, 34, 0, Math.PI * 2);
        ctx.fill();
      }
      const url = canvas.toDataURL("image/png");
      const comma = url.indexOf(",");
      if (comma === -1) return null;
      return { content_type: "image/png", base64: url.slice(comma + 1) };
    } catch (_err) {
      return null;
    }
  }

  function runRehearsalScenario(kind) {
    const nowIso = new Date().toISOString();
    const statusEl = el("rehearsal-status");
    if (kind === "model_missing") {
      const info = reasonInfo("MODEL_UNAVAILABLE");
      statusEl.hidden = false;
      text("rehearsal-status", `${info.teacher} ${info.action}`);
      notice(`${info.teacher} ${info.action}`, "warning");
      return;
    }
    if (kind === "slow_service") {
      const info = reasonInfo("SCAN_TIMEOUT");
      statusEl.hidden = false;
      text("rehearsal-status", `${info.teacher} ${info.action}`);
      notice(`${info.teacher} ${info.action}`, "warning");
      return;
    }

    statusEl.hidden = true;
    const thumb = createRehearsalThumb(kind);
    let rec;
    if (kind === "clear_saturn") {
      rec = {
        scan_id: "rehearsal-clear-saturn",
        is_rehearsal: true,
        received_at: nowIso,
        revision: 0,
        final_label: "saturn",
        accepted: true,
        decider: "ai",
        overrides: [],
        application: null,
        prediction: {
          label: "saturn",
          confidence: 0.91,
          mock: false,
          reason_code: null,
          quality: { status: "pass", hint: "Clear drawing with good lighting." },
          top3: [
            { label: "saturn", confidence: 0.91 },
            { label: "jupiter", confidence: 0.06 },
            { label: "uranus", confidence: 0.03 },
          ],
          thumbnail: thumb,
        },
      };
    } else if (kind === "uncertain_lookalike") {
      rec = {
        scan_id: "rehearsal-lookalike",
        is_rehearsal: true,
        received_at: nowIso,
        revision: 0,
        final_label: "unknown",
        accepted: false,
        decider: "ai",
        overrides: [],
        application: null,
        prediction: {
          label: "unknown",
          confidence: 0.44,
          mock: false,
          reason_code: "CONF_BELOW_THRESHOLD",
          quality: { status: "pass", hint: "Clear photo, AI wants teacher confirmation." },
          top3: [
            { label: "moon", confidence: 0.44 },
            { label: "mercury", confidence: 0.38 },
            { label: "venus", confidence: 0.18 },
          ],
          thumbnail: thumb,
        },
      };
    } else if (kind === "blurry_photo") {
      rec = {
        scan_id: "rehearsal-blurry",
        is_rehearsal: true,
        received_at: nowIso,
        revision: 0,
        final_label: "unknown",
        accepted: false,
        decider: "ai",
        overrides: [],
        application: null,
        prediction: {
          label: "unknown",
          confidence: 0.21,
          mock: false,
          reason_code: "too_blurry",
          quality: { status: "fail", hint: "Photo was too blurry." },
          top3: [
            { label: "mars", confidence: 0.21 },
            { label: "venus", confidence: 0.19 },
            { label: "moon", confidence: 0.16 },
          ],
          thumbnail: thumb,
        },
      };
    } else {
      rec = {
        scan_id: "rehearsal-missing-page",
        is_rehearsal: true,
        received_at: nowIso,
        revision: 0,
        final_label: "unknown",
        accepted: false,
        decider: "ai",
        overrides: [],
        application: null,
        prediction: {
          label: "unknown",
          confidence: 0.12,
          mock: false,
          reason_code: "no_drawing_found",
          quality: { status: "fail", hint: "No drawing was detected on the page." },
          top3: [
            { label: "mercury", confidence: 0.12 },
            { label: "moon", confidence: 0.11 },
            { label: "venus", confidence: 0.1 },
          ],
          thumbnail: thumb,
        },
      };
    }
    syncOverrideLabelOptions(health?.classes);
    renderDetail(rec, true);
    notice("Loaded rehearsal scan. Try approving, correcting, or asking to redraw.", "success");
  }

  async function loadDiagnostics() {
    if (!token || !health) return;
    const data = await api("/v1/diagnostics");
    text("diag-uptime", `${Math.round(Number(data.uptime_seconds || 0))}s`);
    text("diag-requests", String(data.requests_total ?? 0));
    const counts = data.reason_code_counts || {};
    const countEntries = Object.entries(counts);
    const countEl = el("diag-reason-counts");
    if (!countEntries.length) {
      const li = document.createElement("li");
      li.textContent = "No reason codes recorded yet.";
      countEl.replaceChildren(li);
    } else {
      countEl.replaceChildren(...countEntries.map(([code, cnt]) => {
        const li = document.createElement("li");
        const info = reasonInfo(code);
        li.textContent = info ? `${info.short} (${code}): ${cnt}` : `${code}: ${cnt}`;
        return li;
      }));
    }
    const errs = Array.isArray(data.recent_errors) ? data.recent_errors : [];
    const errEl = el("diag-recent-errors");
    if (!errs.length) {
      const li = document.createElement("li");
      li.textContent = "No errors recorded.";
      errEl.replaceChildren(li);
    } else {
      errEl.replaceChildren(...errs.map((item) => {
        const li = document.createElement("li");
        li.textContent = `${item.at} · ${item.route} · HTTP ${item.status} · ${item.reason_code}`;
        return li;
      }));
    }
  }

  function isEditableTarget(target) {
    if (!target) return false;
    const tag = String(target.tagName || "").toUpperCase();
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
    return Boolean(target.isContentEditable);
  }

  function selectNextWaitingScan() {
    const waiting = waitingRecords();
    const list = waiting.length ? waiting : records;
    if (!list.length) return;
    let nextIdx = 0;
    if (selected) {
      const curIdx = list.findIndex((r) => r.scan_id === selected.scan_id);
      if (curIdx !== -1) nextIdx = (curIdx + 1) % list.length;
    }
    const nextRec = list[nextIdx];
    const groupKey = nextRec.student_id || "__unidentified__";
    playerExpanded.set(groupKey, true);
    renderDetail(nextRec, true);
    renderFeed();
    const labelSel = el("override-label");
    if (labelSel && !labelSel.disabled && !labelSel.value) {
      labelSel.focus();
    } else {
      el("save-override").focus();
    }
  }

  // Event wiring
  text("endpoint", window.location.origin);
  el("token").value = "";

  el("connection-badge").addEventListener("click", () => {
    if (isPopoverOpen()) closeConnectionPopover(false);
    else openConnectionPopover();
  });
  el("connection-close").addEventListener("click", () => closeConnectionPopover(true));
  document.addEventListener("click", (event) => {
    if (ignoreOutsideClick || !isPopoverOpen()) return;
    const target = event.target;
    if (target instanceof Node && !el("connection-popover").contains(target) && !el("connection-badge").contains(target)) {
      closeConnectionPopover(false);
    }
  });

  el("chime-toggle").addEventListener("click", () => {
    chimeEnabled = !chimeEnabled;
    if (chimeEnabled) unlockAudio();
    updateChimeButton();
  });

  el("connect-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const entered = el("token").value;
    if (chimeEnabled) unlockAudio();
    action(async () => {
      disconnect();
      if (!entered || entered.length > 256 || !/^[\x20-\x7e]+$/.test(entered)) {
        throw new Error("Enter the exact classroom password (printable ASCII, up to 256 characters).");
      }
      token = entered;
      try {
        await refresh();
      } catch (error) {
        disconnect();
        throw error;
      }
      if (window.SolariaTraining && typeof window.SolariaTraining.onConnect === "function") {
        window.SolariaTraining.onConnect({ request: api, health, notify: notice, setTrainingBadge });
      }
      closeConnectionPopover(false);
      notice("Connected. Monitoring student scans from Minecraft.", "success");
    });
  });

  el("tab-scans").addEventListener("click", () => setActiveTab("scans"));
  el("tab-setup").addEventListener("click", () => setActiveTab("readiness"));
  el("btn-back-to-scans").addEventListener("click", () => setActiveTab("scans"));

  for (let idx = 0; idx < SETUP_SUBTABS.length; idx++) {
    const subDef = SETUP_SUBTABS[idx];
    const tabEl = el(subDef.tabId);
    tabEl.addEventListener("click", () => setActiveTab(subDef.name));
    tabEl.addEventListener("keydown", (event) => {
      let nextIdx = -1;
      if (event.key === "ArrowRight") nextIdx = (idx + 1) % SETUP_SUBTABS.length;
      else if (event.key === "ArrowLeft") nextIdx = (idx - 1 + SETUP_SUBTABS.length) % SETUP_SUBTABS.length;
      else if (event.key === "Home") nextIdx = 0;
      else if (event.key === "End") nextIdx = SETUP_SUBTABS.length - 1;
      if (nextIdx !== -1) {
        event.preventDefault();
        setActiveTab(SETUP_SUBTABS[nextIdx].name);
        el(SETUP_SUBTABS[nextIdx].tabId).focus();
      }
    });
  }

  el("disconnect").addEventListener("click", () => {
    disconnect();
    el("token").focus();
    notice("Disconnected. Classroom password and scan results cleared from this page.");
  });
  el("refresh").addEventListener("click", () => action(refresh));
  el("expand-all").addEventListener("click", () => {
    for (const group of buildPlayerGroups()) playerExpanded.set(group.key, true);
    renderFeed();
  });
  el("collapse-all").addEventListener("click", () => {
    for (const group of buildPlayerGroups()) playerExpanded.set(group.key, false);
    renderFeed();
  });
  el("clear-selection").addEventListener("click", () => {
    if (busy) return;
    renderDetail(null, true);
    renderFeed();
    if (typeof window !== "undefined" && window.innerWidth <= 960) {
      const feed = el("review-feed");
      if (feed && typeof feed.scrollIntoView === "function") feed.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  });

  el("rehearsal-toggle-btn").addEventListener("click", () => {
    rehearsalOpen = !rehearsalOpen;
    controls();
  });
  el("rehearsal-clear-btn").addEventListener("click", () => {
    rehearsalRecord = null;
    rehearsalOpen = false;
    el("rehearsal-status").hidden = true;
    renderDetail(selected, false);
    controls();
  });
  el("rehearsal-run-btn").addEventListener("click", () => {
    runRehearsalScenario(el("rehearsal-select").value);
  });

  el("override-label").addEventListener("change", controls);
  el("decision").addEventListener("change", controls);
  el("override-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const activeRecord = selected || rehearsalRecord;
    if (!activeRecord) return;
    const isApprove = el("decision").value === "approve";
    const chosenLabel = el("override-label").value;
    if (isApprove && !chosenLabel) return;

    if (activeRecord.is_rehearsal) {
      const nextRev = activeRecord.revision + 1;
      const updated = {
        ...activeRecord,
        revision: nextRev,
        final_label: isApprove ? chosenLabel : "unknown",
        accepted: isApprove,
        decider: "teacher",
        overrides: [
          ...(activeRecord.overrides || []),
          {
            label: isApprove ? chosenLabel : "unknown",
            accepted: isApprove,
            note: el("override-note").value.trim(),
            at: new Date().toISOString(),
          },
        ],
      };
      renderDetail(updated, true);
      notice(isApprove
        ? `Rehearsal decision saved (${bodyLabel(chosenLabel)}). Real students would confirm in Minecraft next.`
        : "Rehearsal retake requested. Real students would see a prompt to scan again.", "success");
      return;
    }

    const record = selected;
    const fallbackLabel = (health && Array.isArray(health.classes) && health.classes[0]) || "earth";
    const payload = {
      label: isApprove ? chosenLabel : fallbackLabel,
      note: el("override-note").value,
      revision: record.revision,
      accepted: isApprove,
    };
    action(async () => {
      const result = await api(`/v1/reviews/${record.scan_id}/override`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      renderDetail(result.review, true);
      await refresh();
      notice("Teacher decision saved. Wait for student confirmation in Minecraft below.", "success");
    });
  });

  el("threshold-slider").addEventListener("input", () => {
    thresholdDirty = true;
    updateThresholdPreview();
  });

  async function applyThresholdPct(pct) {
    const clamped = Math.max(30, Math.min(90, Math.round(pct / 5) * 5));
    await action(async () => {
      const nextHealth = await api("/v1/settings/threshold", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ threshold: clamped / 100 }),
      });
      health = nextHealth;
      thresholdDirty = false;
      applyHealthAndFeedToDom();
      notice(`Updated AI review cutoff to ${clamped}% for new scans.`, "success");
    });
  }

  el("threshold-apply-btn").addEventListener("click", () => {
    applyThresholdPct(parseInt(el("threshold-slider").value, 10) || 60);
  });
  el("threshold-reset-btn").addEventListener("click", () => {
    el("threshold-slider").value = "60";
    applyThresholdPct(60);
  });

  el("btn-export-run").addEventListener("click", async () => {
    if (!window.SolariaTraining || typeof window.SolariaTraining.exportSelectedRun !== "function") return;
    await window.SolariaTraining.exportSelectedRun();
  });

  el("diagnostics-details").addEventListener("toggle", () => {
    if (el("diagnostics-details").open && token && health) {
      action(loadDiagnostics);
    }
  });
  el("diagnostics-refresh-btn").addEventListener("click", () => {
    if (token && health) action(loadDiagnostics);
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && isPopoverOpen()) {
      event.preventDefault();
      closeConnectionPopover(true);
      return;
    }
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (activeTab !== "scans" || isPopoverOpen() || isEditableTarget(event.target)) return;
    if (!token || !health) return;

    const key = String(event.key || "").toLowerCase();
    if (key === "n") {
      event.preventDefault();
      selectNextWaitingScan();
      return;
    }
    const activeRecord = selected || rehearsalRecord;
    if (!activeRecord || activeRecord.prediction?.quality?.status !== "pass" || activeRecord.revision >= 20) return;

    if (key === "a") {
      event.preventDefault();
      el("decision").value = "approve";
      controls();
      if (!el("override-label").value) {
        notice("Choose a Solar System body first before approving.", "warning");
        el("override-label").focus();
        return;
      }
      if (!el("save-override").disabled) {
        el("override-form").dispatchEvent(new Event("submit", { cancelable: true }));
      }
    } else if (key === "r") {
      event.preventDefault();
      el("decision").value = "reject";
      controls();
      el("override-note").focus();
    }
  });

  document.addEventListener("visibilitychange", () => {
    syncWaitTimer();
    if (isPageHidden() || !token || !health) return;
    if (dirtyWhileHidden) {
      dirtyWhileHidden = false;
      applyHealthAndFeedToDom();
    }
    if (!busy) action(refresh);
  });

  window.SolariaDashboard = {
    openConnectionPopover,
    setTrainingBadge,
    setActiveTab,
    refreshHealth: () => action(refresh),
    notify: notice,
    updateExportEligibility(runInfo) {
      const btn = el("btn-export-run");
      const summaryEl = el("export-run-summary");
      if (!btn || !summaryEl) return;
      if (!token || !health) {
        text("export-run-summary", "Connect and select a completed Real AI run in Model Training to export it.");
        btn.disabled = true;
        return;
      }
      if (!runInfo || runInfo.mode !== "real" || runInfo.state !== "completed") {
        text("export-run-summary", "Select a completed Real AI run in Model Training to export it as the classroom model.");
        btn.disabled = true;
        return;
      }
      text("export-run-summary", `Selected run: ${runInfo.run_id}. Exporting saves model.onnx for your next restart before class.`);
      btn.disabled = busy;
    },
    showExportResult(res) {
      const banner = el("export-result-banner");
      if (!banner) return;
      if (!res) {
        banner.hidden = true;
        banner.textContent = "";
        return;
      }
      const tierLabel = res.readiness && res.readiness.label ? ` Readiness: ${res.readiness.label}.` : "";
      const restartMsg = res.restart_required ? " Restart SolariaAI before class to load this model." : "";
      const warnMsg = res.active_lesson_warning ? ` ${res.active_lesson_warning}` : "";
      banner.hidden = false;
      banner.className = res.active_lesson_warning ? "notice warning" : "notice success";
      banner.textContent = `Saved ${res.onnx_filename || "model.onnx"} from run ${res.run_id}.${tierLabel}${restartMsg}${warnMsg}`;
    },
  };

  window.addEventListener("pagehide", disconnect);
  setActiveTab("scans");
  controls();
})();
