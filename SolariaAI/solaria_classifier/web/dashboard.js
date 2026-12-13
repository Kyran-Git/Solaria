"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  let token = "", health = null, records = [], selected = null;
  let busy = false, generation = 0, timer = null, activeTab = "scans";
  let lastRetention = null, dirtyWhileHidden = false, pendingDetailReset = false, pendingStaleNotice = false;
  const playerNumbers = new Map();
  const playerExpanded = new Map();
  const text = (id, value) => { el(id).textContent = value; };
  const isPageHidden = () => Boolean(typeof document !== "undefined" && document.hidden);

  const TABS = [
    { name: "scans", tabId: "tab-scans", panelId: "workspace-scans" },
    { name: "training", tabId: "tab-training", panelId: "workspace-training" },
    { name: "how", tabId: "tab-how", panelId: "workspace-how" },
  ];

  function notice(message, kind = "") {
    text("notice", message);
    el("notice").className = `notice ${kind}`.trim();
  }

  function setTrainingBadge(info) {
    const headerBadge = el("header-training-badge");
    const tabBadge = el("training-tab-badge");
    headerBadge.hidden = true;
    headerBadge.textContent = "";
    headerBadge.className = "badge training-header-badge";

    const state = typeof info === "string" ? info : (info && info.state) || "";
    const tone = info && typeof info === "object" ? info.tone : "";
    const isReady = state === "ready" || (info && typeof info === "object" && info.visible === false && (tone === "ok" || state === "ready"));
    const isRunning = state === "running" || tone === "running";

    if (isReady) {
      tabBadge.hidden = true;
      tabBadge.textContent = "";
      tabBadge.className = "tab-status-badge";
      return;
    }
    if (isRunning) {
      tabBadge.hidden = false;
      tabBadge.textContent = (info && typeof info === "object" && (info.tabText || info.text)) || "Training";
      tabBadge.className = "tab-status-badge is-running";
      return;
    }
    tabBadge.hidden = false;
    tabBadge.textContent = "Needs attention";
    tabBadge.className = "tab-status-badge is-warn";
  }

  let ignoreOutsideClick = false;

  function isPopoverOpen() {
    return !el("connection-popover").hidden;
  }

  function openConnectionPopover() {
    ignoreOutsideClick = true;
    setTimeout(() => { ignoreOutsideClick = false; }, 0);
    el("connection-popover").hidden = false;
    el("connection-badge").setAttribute("aria-expanded", "true");
    if (token && health) {
      el("connection-close").focus();
    } else {
      el("token").focus();
    }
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
    const matched = TABS.find((tab) => tab.name === tabName) || TABS[0];
    activeTab = matched.name;
    for (const tab of TABS) {
      const isSelected = tab.name === activeTab;
      const tabEl = el(tab.tabId);
      tabEl.setAttribute("aria-selected", String(isSelected));
      tabEl.setAttribute("tabindex", isSelected ? "0" : "-1");
      el(tab.panelId).hidden = !isSelected;
    }
    if (window.SolariaTraining && typeof window.SolariaTraining.onTabChange === "function") {
      window.SolariaTraining.onTabChange(activeTab);
    }
  }

  function controls() {
    const connected = Boolean(token && health);
    const hasScans = connected && records.length > 0;
    const isReject = el("decision").value === "reject";
    const hasLabelChoice = Boolean(el("override-label").value);
    const hostLabel = window.location.host || window.location.origin;
    el("token").disabled = busy || connected;
    el("token-field-wrap").hidden = connected;
    el("connect").disabled = busy;
    el("connect").hidden = connected;
    el("disconnect").disabled = !token;
    el("disconnect").hidden = !connected;
    el("refresh").disabled = busy || !connected;
    el("expand-all").disabled = busy || !hasScans;
    el("collapse-all").disabled = busy || !hasScans;
    el("clear-selection").disabled = busy || !selected;
    el("override-label-wrap").hidden = isReject;
    el("override-label").disabled = busy || !connected || !selected || isReject;
    el("override-label").required = !isReject;
    el("save-override").disabled = busy || !connected || !selected || selected.prediction.quality.status !== "pass" || selected.revision >= 20 || (!isReject && !hasLabelChoice);
    text("connection-badge-text", connected ? `Connected · ${hostLabel}` : "Not connected · Connect");
    el("connection-badge").className = `connection-btn${connected ? " is-connected" : ""}`;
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
          rawId,
          label: rawId ? `Player ${playerNumbers.get(key)}` : "Unidentified student",
          shortId: rawId ? (rawId.length > 12 ? rawId.slice(0, 8) : rawId) : "",
          scans: [],
        };
        groupsByKey.set(key, group);
      }
      group.scans.push(record);
    }
    return Array.from(groupsByKey.values());
  }

  function statusForScan(record) {
    const p = record.prediction;
    if (p.quality && p.quality.status !== "pass") {
      return {
        tone: "err",
        text: `quality fail${p.reason_code ? ` (${p.reason_code})` : ""} · not accepted`,
      };
    }
    if (!record.accepted && record.decider === "teacher") {
      return { tone: "err", text: `rejected · rev ${record.revision}` };
    }
    if (!record.accepted) {
      return { tone: "warn", text: p.reason_code || "needs review" };
    }
    if (record.decider === "teacher") {
      return { tone: "info", text: `accepted · teacher · rev ${record.revision}` };
    }
    return { tone: "ok", text: `accepted · ${record.decider} · rev ${record.revision}` };
  }

  function disconnect() {
    generation++;
    clearTimeout(timer);
    token = ""; health = null; records = []; selected = null;
    lastRetention = null; dirtyWhileHidden = false; pendingDetailReset = false; pendingStaleNotice = false;
    playerNumbers.clear();
    playerExpanded.clear();
    el("token").value = "";
    el("override-note").value = "";
    el("override-label").replaceChildren();
    el("review-feed").replaceChildren();
    el("history").replaceChildren();
    el("history").className = "well";
    el("top3").replaceChildren();
    for (const id of ["review-student", "ai-result", "quality", "final-result", "quality-hint", "application-status"]) text(id, "");
    el("quality-hint").className = "quality-hint";
    el("thumbnail").hidden = true;
    el("thumbnail").removeAttribute("src");
    el("decision").value = "approve";
    el("review-empty").hidden = false;
    el("review-content").hidden = true;
    el("mock-warning").hidden = true;
    el("review-mock-warning").hidden = true;
    text("mode", "Not connected");
    for (const id of ["model", "threshold", "queue"]) text(id, "—");
    el("classes").replaceChildren(document.createTextNode("Connect to load supported classes."));
    text("scan-count", "0 scans");
    text("feed-empty", "Connect to monitor scans. No sample or student results are fabricated.");
    el("feed-empty").hidden = false;
    setTrainingBadge("not-connected");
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
          ...options, headers: { ...options.headers, Authorization: `Bearer ${token}` },
          credentials: "omit", cache: "no-store", redirect: "error", signal: abort.signal,
        });
      } catch (err) {
        if (err && err.name === "AbortError") throw err;
        const hostLabel = window.location.host || window.location.origin;
        throw new Error(`Can't reach the service at ${hostLabel}. Check that it is running, then press Connect.`);
      }
      const payload = await response.json();
      if (session !== generation) throw new Error("Connection changed; reconnect to refresh.");
      if (response.status === 401) disconnect();
      if (!response.ok) throw new Error(`${payload.reason_code || response.status}: ${payload.message || "Request failed."}`);
      return payload;
    } finally { clearTimeout(timeout); }
  }

  function renderDetail(record, reset = false) {
    selected = record;
    el("review-empty").hidden = Boolean(record);
    el("review-content").hidden = !record;
    if (!record) {
      el("review-mock-warning").hidden = true;
      el("thumbnail").hidden = true;
      el("thumbnail").removeAttribute("src");
      el("override-note").value = "";
      el("top3").replaceChildren();
      el("history").replaceChildren();
      el("history").className = "well";
      for (const id of ["review-student", "ai-result", "quality", "final-result", "quality-hint", "application-status"]) text(id, "");
      el("quality-hint").className = "quality-hint";
      controls();
      return;
    }
    text("application-status", record.application ? `Minecraft: ${record.application.status} · revision ${record.application.revision} (not a travel confirmation)` : "Minecraft has not acknowledged this decision.");
    const p = record.prediction;
    el("review-mock-warning").hidden = !p.mock;
    const rawId = record.student_id || "";
    const studentDisplay = rawId && playerNumbers.has(rawId)
      ? `Player ${playerNumbers.get(rawId)} (${rawId})`
      : (rawId || "Unidentified student");
    text("review-student", `${studentDisplay} · req ${p.request_id} · ${new Date(record.received_at).toLocaleString()}`);
    text("ai-result", `${p.label} · ${(p.confidence * 100).toFixed(1)}%${p.mock ? " · MOCK" : ""}`);
    text("quality", `${p.quality.status}${p.reason_code ? ` · ${p.reason_code}` : ""}`);
    text("quality-hint", p.quality.hint);
    el("quality-hint").className = p.quality.status === "pass" ? "quality-hint" : "quality-hint is-fail";
    const isTeacherRejected = !record.accepted && record.decider === "teacher";
    text("final-result", isTeacherRejected
      ? `rejected (rescan requested) · ${record.decider} · rev ${record.revision}`
      : `${record.final_label} · ${record.accepted ? "accepted" : "not accepted"} · ${record.decider} · rev ${record.revision}`);
    el("thumbnail").hidden = !p.thumbnail;
    el("thumbnail").removeAttribute("src");
    if (p.thumbnail && p.thumbnail.content_type === "image/png") el("thumbnail").src = `data:image/png;base64,${p.thumbnail.base64}`;
    el("top3").replaceChildren(...p.top3.map((prediction) => {
      const item = document.createElement("li");
      const nameSpan = document.createElement("span");
      nameSpan.textContent = prediction.label;
      const confSpan = document.createElement("span");
      confSpan.textContent = `${(prediction.confidence * 100).toFixed(1)}%`;
      item.append(nameSpan, confSpan);
      return item;
    }));
    if (reset) {
      el("override-note").value = "";
      const hasValidClass = Boolean(health && health.classes.includes(record.final_label));
      el("override-label").value = (hasValidClass && !isTeacherRejected) ? record.final_label : "";
      el("decision").value = isTeacherRejected ? "reject" : "approve";
    }
    if (record.overrides.length === 0) {
      el("history").className = "well empty-history";
      const emptyItem = document.createElement("li");
      emptyItem.textContent = "No teacher overrides yet.";
      el("history").replaceChildren(emptyItem);
    } else {
      el("history").className = "well";
      el("history").replaceChildren(...record.overrides.map((entry) => {
        const item = document.createElement("li");
        const decisionLabel = entry.accepted === false ? "rejected (rescan requested)" : entry.label;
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
    button.setAttribute("aria-pressed", String(selected?.scan_id === record.scan_id));

    const topRow = document.createElement("div");
    topRow.className = "scan-row-top";

    const titleWrap = document.createElement("span");
    titleWrap.className = "scan-title";
    const labelSpan = document.createElement("span");
    labelSpan.textContent = p.label === "unknown" && record.accepted && record.final_label && record.final_label !== p.label
      ? `${record.final_label} (AI: ${p.label})`
      : p.label;
    const confSpan = document.createElement("span");
    confSpan.className = "scan-conf";
    confSpan.textContent = `(${(p.confidence * 100).toFixed(1)}% AI${p.reason_code ? ` · ${p.reason_code}` : ""})`;
    titleWrap.append(labelSpan, confSpan);

    const timeSpan = document.createElement("span");
    timeSpan.className = "scan-time";
    timeSpan.textContent = new Date(record.received_at).toLocaleTimeString();
    topRow.append(titleWrap, timeSpan);

    const subRow = document.createElement("div");
    subRow.className = "scan-row-sub";
    const isTeacherRejected = !record.accepted && record.decider === "teacher";
    const effSpan = document.createElement("span");
    effSpan.textContent = `${isTeacherRejected ? "rejected" : record.final_label}${p.mock ? " · MOCK" : ""}`;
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
      }
    });
    return button;
  }

  function renderFeed() {
    const groups = buildPlayerGroups();
    text("scan-count", records.length === 0
      ? "0 scans"
      : `${records.length} ${records.length === 1 ? "scan" : "scans"} · ${groups.length} ${groups.length === 1 ? "player" : "players"}`);
    el("feed-empty").hidden = records.length > 0;
    text("feed-empty", token && health
      ? "Waiting for in-game scan submissions from Minecraft. Approved scans unlock Build travel once both student and teacher confirm."
      : "Connect to monitor scans. No sample or student results are fabricated.");

    groups.forEach((group, idx) => {
      if (!playerExpanded.has(group.key)) {
        const hasSelected = Boolean(selected && group.scans.some((scan) => scan.scan_id === selected.scan_id));
        playerExpanded.set(group.key, groups.length <= 4 || idx === 0 || hasSelected);
      }
    });

    el("review-feed").replaceChildren(...groups.map((group) => {
      const expanded = Boolean(playerExpanded.get(group.key));
      const container = document.createElement("div");
      container.className = "player-group";

      const headerBtn = document.createElement("button");
      headerBtn.type = "button";
      headerBtn.className = "player-toggle";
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
      if (group.shortId) {
        const idTag = document.createElement("span");
        idTag.className = "player-id-tag";
        idTag.textContent = group.shortId;
        idTag.title = group.rawId;
        leftSpan.append(idTag);
      }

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
  }

  function syncOverrideLabelOptions() {
    if (!health || el("override-label").options.length) return;
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.disabled = true;
    placeholder.textContent = "Choose a Solar System body...";
    el("override-label").replaceChildren(
      placeholder,
      ...health.classes.map((label) => {
        const option = document.createElement("option");
        option.value = label;
        option.textContent = label;
        return option;
      })
    );
  }

  function applyHealthAndFeedToDom() {
    if (!health) return;
    text("mode", health.mock ? "MOCK · synthetic" : "ONNX · inference");
    text("model", health.model);
    text("threshold", `${(health.threshold * 100).toFixed(0)}%`);
    text("queue", `${health.queue.in_flight} / ${health.queue.pending}`);
    const classesLabel = document.createElement("span");
    classesLabel.className = "classes-label";
    classesLabel.textContent = "Classes:";
    const classChips = health.classes.map((cls) => {
      const chip = document.createElement("span");
      chip.className = "class-chip";
      chip.textContent = cls;
      return chip;
    });
    el("classes").replaceChildren(classesLabel, ...classChips);
    el("mock-warning").hidden = !health.mock;
    syncOverrideLabelOptions();
    if (lastRetention) {
      text("retention", `Refresh every 3 seconds · newest ${lastRetention.capacity} scans · ${lastRetention.ttl_seconds / 3600} hour expiry · memory only`);
    }
    if (pendingDetailReset) {
      pendingDetailReset = false;
      renderDetail(null);
    } else if (selected) {
      text("application-status", selected.application ? `Minecraft: ${selected.application.status} · revision ${selected.application.revision} (not a travel confirmation)` : "Minecraft has not acknowledged this decision.");
    }
    if (pendingStaleNotice) {
      pendingStaleNotice = false;
      notice("This review changed in another console. Select its row again before overriding.", "warning");
    }
    renderFeed();
    controls();
  }

  async function refresh() {
    const nextHealth = await api("/v1/health");
    const feed = await api("/v1/reviews");
    health = nextHealth; records = feed.reviews; lastRetention = feed.retention;
    if (selected) {
      const next = records.find((record) => record.scan_id === selected.scan_id);
      // Do not silently replace a revision while the teacher is composing an override.
      // The server will reject stale submissions; selecting the row reloads it.
      if (next && next.revision === selected.revision) {
        selected = next;
      } else if (!next) {
        selected = null;
        pendingDetailReset = true;
      } else if (next.revision !== selected.revision) {
        pendingStaleNotice = true;
      }
    }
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
    busy = true; clearTimeout(timer); controls();
    try { await fn(); }
    catch (error) { notice(error.name === "AbortError" ? "Service timed out; retry." : error.message, "error"); }
    finally { busy = false; controls(); schedule(); }
  }

  text("endpoint", window.location.origin);
  el("token").value = "";

  el("connection-badge").addEventListener("click", () => {
    if (isPopoverOpen()) closeConnectionPopover(false);
    else openConnectionPopover();
  });
  el("connection-close").addEventListener("click", () => closeConnectionPopover(true));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && isPopoverOpen()) {
      event.preventDefault();
      closeConnectionPopover(true);
    }
  });
  document.addEventListener("click", (event) => {
    if (ignoreOutsideClick || !isPopoverOpen()) return;
    const target = event.target;
    if (target instanceof Node && !el("connection-popover").contains(target) && !el("connection-badge").contains(target)) {
      closeConnectionPopover(false);
    }
  });

  el("connect-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const entered = el("token").value;
    action(async () => {
      disconnect();
      if (!entered || entered.length > 256 || !/^[\x20-\x7e]+$/.test(entered)) throw new Error("Enter the exact printable startup token, without Bearer.");
      token = entered;
      try { await refresh(); } catch (error) { disconnect(); throw error; }
      if (window.SolariaTraining && typeof window.SolariaTraining.onConnect === "function") {
        window.SolariaTraining.onConnect({ request: api, health, notify: notice, setTrainingBadge });
      }
      closeConnectionPopover(false);
      notice("Connected. Monitoring in-game classifications.", "success");
    });
  });

  for (let idx = 0; idx < TABS.length; idx++) {
    const tabDef = TABS[idx];
    const tabEl = el(tabDef.tabId);
    tabEl.addEventListener("click", () => setActiveTab(tabDef.name));
    tabEl.addEventListener("keydown", (event) => {
      let nextIdx = -1;
      if (event.key === "ArrowRight") nextIdx = (idx + 1) % TABS.length;
      else if (event.key === "ArrowLeft") nextIdx = (idx - 1 + TABS.length) % TABS.length;
      else if (event.key === "Home") nextIdx = 0;
      else if (event.key === "End") nextIdx = TABS.length - 1;
      if (nextIdx !== -1) {
        event.preventDefault();
        setActiveTab(TABS[nextIdx].name);
        el(TABS[nextIdx].tabId).focus();
      }
    });
  }

  el("disconnect").addEventListener("click", () => {
    disconnect();
    if (isPopoverOpen()) el("token").focus();
    notice("Disconnected. Token and classroom results cleared from this page.");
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
  });
  el("override-label").addEventListener("change", controls);
  el("decision").addEventListener("change", controls);
  el("override-form").addEventListener("submit", (event) => {
    event.preventDefault();
    if (!selected) return;
    const record = selected;
    const isApprove = el("decision").value === "approve";
    const chosenLabel = el("override-label").value;
    if (isApprove && !chosenLabel) return;
    const fallbackLabel = (health && Array.isArray(health.classes) && health.classes[0]) || "earth";
    const payload = {
      label: isApprove ? chosenLabel : fallbackLabel,
      note: el("override-note").value,
      revision: record.revision,
      accepted: isApprove,
    };
    action(async () => {
      const result = await api(`/v1/reviews/${record.scan_id}/override`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      renderDetail(result.review, true);
      await refresh();
      notice("Teacher decision saved. Wait for Minecraft acknowledgement below; this is not a build or travel confirmation.", "success");
    });
  });

  document.addEventListener("visibilitychange", () => {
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
  };

  window.addEventListener("pagehide", disconnect);
  setTrainingBadge("not-connected");
  controls();
})();
