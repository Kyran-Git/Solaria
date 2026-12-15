"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const text = (id, value) => {
    const node = el(id);
    if (node) node.textContent = value;
  };

  const DISPLAY_NAMES = {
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

  const EPOCH_PRESETS = [5, 10, 20, 30, 50, 100];
  const CHANCE_TOLERANCE = 0.01;
  const SMALL_VAL_SET_THRESHOLD = 50;

  let bridge = null;
  let connected = false;
  let activeTab = "scans";
  let audience = "classroom";
  let sessionGen = 0;

  let datasetInfo = null;
  let defaultsApplied = false;
  let runsList = [];
  let statusInfo = null;
  let selectedRunId = "";
  let currentRun = null;
  let lastApiError = "";

  let settingsOpen = false;
  let selectedSampleId = "";
  let selectedHowSampleId = "";
  let scrubEpoch = 1;
  let followLive = true;
  let playTimer = null;
  let pollTimer = null;
  let startingOrStopping = false;

  function prefersReducedMotion() {
    return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function createSvgElement(svgRoot, tag, attrs) {
    const node = document.createElementNS(svgRoot.namespaceURI, tag);
    if (attrs) {
      for (const [key, val] of Object.entries(attrs)) {
        node.setAttribute(key, String(val));
      }
    }
    return node;
  }

  function getSummary(run) {
    return run?.dataset_summary || datasetInfo?.dataset_summary || null;
  }

  function getNumClasses(run) {
    const summary = getSummary(run);
    if (Array.isArray(summary?.per_class) && summary.per_class.length > 0) {
      return summary.per_class.length;
    }
    if (Array.isArray(summary?.classes) && summary.classes.length > 0) {
      return summary.classes.length;
    }
    if (Array.isArray(run?.tracked_samples) && run.tracked_samples.length > 0) {
      return run.tracked_samples.length;
    }
    if (Array.isArray(run?.latest_evaluation?.per_class) && run.latest_evaluation.per_class.length > 0) {
      return run.latest_evaluation.per_class.length;
    }
    if (Array.isArray(run?.latest_evaluation?.classes) && run.latest_evaluation.classes.length > 0) {
      return run.latest_evaluation.classes.length;
    }
    return 10;
  }

  function getValCount(run) {
    const summary = getSummary(run);
    if (typeof summary?.splits?.val === "number" && summary.splits.val > 0) {
      return summary.splits.val;
    }
    if (Array.isArray(run?.latest_evaluation?.per_class) && run.latest_evaluation.per_class.length > 0) {
      const supportSum = run.latest_evaluation.per_class.reduce(
        (acc, item) => acc + Number(item.support || 0),
        0
      );
      if (supportSum > 0) return supportSum;
    }
    if (Array.isArray(run?.tracked_samples) && run.tracked_samples.length > 0) {
      return run.tracked_samples.length;
    }
    return 0;
  }

  function plannedTotalEpochs(run) {
    return run?.config?.epochs ?? statusInfo?.total_epochs ?? 0;
  }

  function bestEpochForRun(run) {
    if (!run?.epochs?.length) return null;
    return (run.best_epoch != null && run.epochs.find((ep) => ep.epoch === run.best_epoch))
      || run.epochs.reduce((best, ep) => (ep.val_accuracy >= best.val_accuracy ? ep : best), run.epochs[0]);
  }

  function latestEpochForRun(run) {
    if (!run?.epochs?.length) return null;
    return run.epochs[run.epochs.length - 1];
  }

  function isStuckAtChance(run) {
    const epochs = Array.isArray(run?.epochs) ? run.epochs : [];
    if (epochs.length < 3) return false;
    const summary = getSummary(run);
    const numClasses = (Array.isArray(summary?.per_class) && summary.per_class.length)
      || (Array.isArray(summary?.classes) && summary.classes.length)
      || (Array.isArray(run?.tracked_samples) && run.tracked_samples.length)
      || (Array.isArray(run?.latest_evaluation?.per_class) && run.latest_evaluation.per_class.length)
      || (Array.isArray(run?.latest_evaluation?.classes) && run.latest_evaluation.classes.length)
      || 0;
    if (numClasses <= 0) return false;
    const chance = 1 / numClasses;
    return epochs.every(
      (ep) => typeof ep.val_accuracy === "number" && Math.abs(ep.val_accuracy - chance) <= CHANCE_TOLERANCE + 1e-9
    );
  }

  function planetLabel(raw, summary) {
    if (!raw) return "Unknown";
    if (summary && Array.isArray(summary.per_class)) {
      const hit = summary.per_class.find((item) => item.label === raw);
      if (hit && hit.display_name) return hit.display_name;
    }
    return DISPLAY_NAMES[raw] || raw;
  }

  function formatPct(value, digits = 1) {
    if (typeof value !== "number" || Number.isNaN(value)) return "—";
    return `${(value * 100).toFixed(digits)}%`;
  }

  function formatCleanPct(value) {
    if (typeof value !== "number" || Number.isNaN(value)) return "—";
    const pct = value * 100;
    const rounded1 = Math.round(pct * 10) / 10;
    if (Math.abs(rounded1 - Math.round(rounded1)) < 1e-9) {
      return `${Math.round(rounded1)}%`;
    }
    return `${rounded1.toFixed(1)}%`;
  }

  function formatNum(value, digits = 3) {
    if (typeof value !== "number" || Number.isNaN(value)) return "—";
    return value.toFixed(digits);
  }

  function formatDuration(seconds) {
    if (typeof seconds !== "number" || Number.isNaN(seconds)) return "—";
    if (seconds < 60) return `${seconds.toFixed(1)}s`;
    const mins = Math.floor(seconds / 60);
    const rem = Math.round(seconds % 60);
    return `${mins}m ${rem}s`;
  }

  function formatStatusWord(state) {
    if (state === "completed") return "finished";
    if (state === "running") return "running";
    if (state === "cancelled") return "stopped";
    if (state === "failed") return "failed";
    return state || "idle";
  }

  function formatShortRunId(runId) {
    if (!runId) return "";
    return String(runId).replace(/^(\d{8})T.*$/, "$1");
  }

  function tokenColor(name, fallback) {
    const val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return val || fallback;
  }

  function thumbSrc(thumb) {
    if (!thumb || !thumb.base64) return "";
    const mime = thumb.content_type || "image/png";
    return `data:${mime};base64,${thumb.base64}`;
  }

  function syncTabBadge(badgeState) {
    if (window.SolariaDashboard && typeof window.SolariaDashboard.setTrainingBadge === "function") {
      window.SolariaDashboard.setTrainingBadge(badgeState);
      return;
    }
    if (bridge && typeof bridge.setTrainingBadge === "function") {
      bridge.setTrainingBadge(badgeState);
    }
  }

  function setSettingsOpen(open) {
    settingsOpen = Boolean(open);
    const panel = el("train-settings-panel");
    const toggleBtn = el("btn-toggle-settings");
    if (panel) panel.hidden = !settingsOpen;
    if (toggleBtn) toggleBtn.setAttribute("aria-expanded", String(settingsOpen));
  }

  function updatePlayButtonLabel() {
    const playBtn = el("scrubber-play");
    if (!playBtn) return;
    if (playTimer) {
      playBtn.textContent = "Pause";
      playBtn.setAttribute("aria-label", "Pause epoch playback");
    } else if (prefersReducedMotion()) {
      playBtn.textContent = "Next epoch";
      playBtn.setAttribute("aria-label", "Step to next epoch (automatic playback disabled for reduced motion)");
    } else {
      playBtn.textContent = "Play";
      playBtn.setAttribute("aria-label", "Play through epochs");
    }
  }

  function stopPlayback() {
    if (playTimer) {
      clearInterval(playTimer);
      playTimer = null;
    }
    updatePlayButtonLabel();
  }

  function stopPolling() {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function shouldPollTraining() {
    if (!connected || (typeof document !== "undefined" && document.hidden)) return false;
    if (activeTab === "training") return true;
    return Boolean(statusInfo && statusInfo.state === "running");
  }

  function schedulePoll() {
    stopPolling();
    if (!shouldPollTraining()) return;
    const isRunning = statusInfo && statusInfo.state === "running";
    const intervalMs = activeTab === "training" ? (isRunning ? 1500 : 6000) : 6000;
    const capturedGen = sessionGen;
    pollTimer = setTimeout(() => {
      if (!shouldPollTraining() || capturedGen !== sessionGen) return;
      pollTick(capturedGen);
    }, intervalMs);
  }

  function syncEpochPresetButtons(val, disabled) {
    const num = Number(val);
    for (const preset of EPOCH_PRESETS) {
      const btn = el(`preset-epochs-${preset}`);
      if (!btn) continue;
      btn.setAttribute("aria-pressed", String(num === preset));
      if (typeof disabled === "boolean") btn.disabled = disabled;
    }
  }

  function updateControls() {
    const isRunning = Boolean(statusInfo && statusInfo.state === "running");
    const hasRuns = runsList.length > 0;
    const torchOk = Boolean(datasetInfo && datasetInfo.torch_available);

    const runSelect = el("train-run-select");
    if (runSelect) runSelect.disabled = !connected || !hasRuns;
    const refreshBtn = el("train-refresh");
    if (refreshBtn) refreshBtn.disabled = !connected;

    const disableForm = !connected || isRunning || startingOrStopping;
    for (const id of [
      "train-mode",
      "train-epochs",
      "train-backbone",
      "train-warmup",
      "train-batch-size",
      "train-seed",
      "train-early-stopping",
      "train-early-patience",
      "train-start-btn",
    ]) {
      const node = el(id);
      if (node) node.disabled = disableForm;
    }
    const epochsInput = el("train-epochs");
    syncEpochPresetButtons(epochsInput ? epochsInput.value : 20, disableForm);

    const stopBtn = el("train-stop-btn");
    if (stopBtn) stopBtn.disabled = !connected || !isRunning || startingOrStopping;

    const modeSelect = el("train-mode");
    if (modeSelect) {
      const realOption = Array.from(modeSelect.options).find((opt) => opt.value === "real");
      if (realOption) {
        realOption.disabled = connected && datasetInfo ? !(torchOk && datasetInfo.available) : false;
        if (realOption.disabled && modeSelect.value === "real") {
          modeSelect.value = "demo";
        }
      }
    }
    const isRealMode = Boolean(modeSelect && modeSelect.value === "real");
    const pretrainedCb = el("train-pretrained");
    if (pretrainedCb) {
      pretrainedCb.disabled = disableForm || !isRealMode || !(torchOk && datasetInfo && datasetInfo.available);
    }
    if (!connected || !datasetInfo) {
      text("train-pretrained-note", "Uses cached ImageNet weights so small drawing sets learn faster (Real AI training only).");
    } else if (!isRealMode) {
      text("train-pretrained-note", "Uses cached ImageNet weights so small drawing sets learn faster. Switch Training mode to Real AI training to configure.");
    } else {
      text("train-pretrained-note", "Uses cached ImageNet weights so small drawing sets learn faster. Uncheck to train from scratch.");
    }

    const memWarn = el("train-memory-warning");
    if (memWarn) memWarn.hidden = !(connected && isRealMode);

    const cacheWarn = el("train-cache-warning");
    if (cacheWarn) {
      const selectedBackbone = el("train-backbone") ? el("train-backbone").value : "mobilenet_v3_small";
      const cached = datasetInfo?.cached_backbones;
      const isUncached = Array.isArray(cached)
        ? !cached.includes(selectedBackbone)
        : Boolean(cached && typeof cached === "object" && cached[selectedBackbone] === false);
      const missingCache = Boolean(
        connected && isRealMode && pretrainedCb && pretrainedCb.checked && isUncached
      );
      if (missingCache) {
        const warnings = Array.isArray(datasetInfo?.cache_warnings) ? datasetInfo.cache_warnings : [];
        const matched = warnings.find((w) => String(w).includes(selectedBackbone));
        cacheWarn.textContent = matched || `Offline pretrained weights for ${selectedBackbone} are not cached. Run cache-weights while online first.`;
        cacheWarn.hidden = false;
      } else {
        cacheWarn.hidden = true;
        cacheWarn.textContent = "";
      }
    }

    if (!connected) {
      text("train-mode-note", "Connect to inspect dataset availability and Real AI training support.");
    } else if (!datasetInfo) {
      text("train-mode-note", "Loading dataset capabilities...");
    } else if (!torchOk) {
      text(
        "train-mode-note",
        `Demo preview is ready (${datasetInfo.dataset_source || "dataset"}). Real AI training is disabled because PyTorch is not installed.`
      );
    } else if (!datasetInfo.available) {
      text(
        "train-mode-note",
        "No local drawing folders found on disk. Demo preview can still run using generated sketches."
      );
    } else {
      text(
        "train-mode-note",
        `Dataset source: ${datasetInfo.dataset_source}. Both Demo preview and Real AI training are available.`
      );
    }

    if (window.SolariaDashboard && typeof window.SolariaDashboard.updateExportEligibility === "function") {
      window.SolariaDashboard.updateExportEligibility(currentRun);
    }
  }

  function applyDatasetDefaults() {
    if (!datasetInfo || defaultsApplied) return;
    const backbones = Array.isArray(datasetInfo.supported_backbones) && datasetInfo.supported_backbones.length
      ? datasetInfo.supported_backbones
      : ["mobilenet_v3_small", "mobilenet_v3_large", "resnet18", "efficientnet_b0"];
    const bbSelect = el("train-backbone");
    if (bbSelect) {
      bbSelect.replaceChildren(...backbones.map((name) => {
        const opt = document.createElement("option");
        opt.value = name;
        opt.textContent = name;
        return opt;
      }));
    }
    const defs = datasetInfo.defaults || {};
    if (bbSelect && defs.backbone && backbones.includes(defs.backbone)) bbSelect.value = defs.backbone;
    const epNode = el("train-epochs");
    if (epNode) {
      const defEp = typeof defs.epochs === "number" && EPOCH_PRESETS.includes(defs.epochs) ? defs.epochs : 20;
      epNode.value = String(defEp);
      syncEpochPresetButtons(defEp);
    }
    if (typeof defs.warmup_epochs === "number") {
      const node = el("train-warmup");
      if (node) node.value = String(defs.warmup_epochs);
    }
    if (typeof defs.batch_size === "number") {
      const node = el("train-batch-size");
      if (node) node.value = String(defs.batch_size);
    }
    if (typeof defs.seed === "number") {
      const node = el("train-seed");
      if (node) node.value = String(defs.seed);
    }
    const earlyCb = el("train-early-stopping");
    if (earlyCb) {
      earlyCb.checked = typeof defs.early_stopping === "boolean" ? defs.early_stopping : true;
    }
    const patienceNode = el("train-early-patience");
    if (patienceNode && typeof defs.early_stopping_patience === "number") {
      patienceNode.value = String(defs.early_stopping_patience);
    }
    const pretrainedCb = el("train-pretrained");
    if (pretrainedCb) {
      pretrainedCb.checked = typeof defs.pretrained === "boolean" ? defs.pretrained : true;
    }
    defaultsApplied = true;
  }

  function renderRunSelector() {
    const select = el("train-run-select");
    if (!select) return;
    if (!runsList.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = connected ? "No training runs yet" : "No runs yet";
      select.replaceChildren(opt);
      select.value = "";
      return;
    }
    const buildOption = (item) => {
      const opt = document.createElement("option");
      opt.value = item.run_id;
      const modeLabel = item.mode === "real" ? "Real AI" : "Demo preview";
      const statusWord = formatStatusWord(item.state);
      const totalEp = Number(item.total_epochs || 0);
      const epPart = totalEp > 0 ? ` · ${totalEp} ${totalEp === 1 ? "round" : "rounds"}` : "";
      const accPart = typeof item.best_val_accuracy === "number" ? ` · best check ${formatCleanPct(item.best_val_accuracy)}` : "";
      const livePrefix = statusInfo && statusInfo.run_id === item.run_id && statusInfo.state === "running" ? "[LIVE] " : "";
      opt.textContent = `${livePrefix}${item.run_id} · ${modeLabel} · ${statusWord}${epPart}${accPart}`;
      return opt;
    };
    const realRuns = runsList.filter((item) => item.mode === "real");
    const demoRuns = runsList.filter((item) => item.mode !== "real");
    const children = [];
    if (realRuns.length) {
      const grp = document.createElement("optgroup");
      grp.label = "Real AI runs";
      grp.append(...realRuns.map(buildOption));
      children.push(grp);
    }
    if (demoRuns.length) {
      const grp = document.createElement("optgroup");
      grp.label = "Demo previews (simulated, not real accuracy)";
      grp.append(...demoRuns.map(buildOption));
      children.push(grp);
    }
    select.replaceChildren(...children);
    if (selectedRunId && runsList.some((r) => r.run_id === selectedRunId)) {
      select.value = selectedRunId;
    }
  }

  function renderProgressStrip(run, activeState, isReady) {
    const strip = el("verdict-progress-strip");
    const isRunning = activeState === "running";
    if (strip) strip.hidden = !isRunning;

    const phase = run ? run.phase : (statusInfo ? statusInfo.phase : null);
    const steps = [
      el("phase-step-preparing"),
      el("phase-step-warmup"),
      el("phase-step-fine-tuning"),
      el("phase-step-ready"),
    ].filter(Boolean);
    for (const node of steps) node.className = "phase-step";

    if (isRunning) {
      let activeIdx = 0;
      if (phase === "preparing") activeIdx = 0;
      else if (phase === "warmup") activeIdx = 1;
      else if (phase === "fine_tuning" || phase === "evaluating") activeIdx = 2;
      steps.forEach((node, idx) => {
        if (idx < activeIdx) node.classList.add("is-done");
        else if (idx === activeIdx) node.classList.add("is-active");
      });
    } else if (activeState === "completed") {
      steps.forEach((node, idx) => {
        if (idx < 3) {
          node.classList.add("is-done");
        } else if (isReady) {
          node.classList.add("is-ready-ok");
        }
      });
    } else if (activeState === "cancelled" || activeState === "failed") {
      const lastPhase = run?.epochs?.length ? run.epochs[run.epochs.length - 1].phase : phase;
      const stoppedIdx = lastPhase === "warmup" ? 1 : (lastPhase === "fine_tuning" || lastPhase === "evaluating" ? 2 : 0);
      steps.forEach((node, idx) => {
        if (idx < stoppedIdx) node.classList.add("is-done");
        else if (idx === stoppedIdx) node.classList.add("is-stopped");
      });
    }

    const totalEpochs = plannedTotalEpochs(run);
    const currentEpoch = run ? (run.epochs?.length || 0) : (statusInfo?.epoch ?? 0);
    let pct = 0;
    if (activeState === "completed") {
      pct = 100;
    } else if (statusInfo && statusInfo.run_id === run?.run_id && typeof statusInfo.progress === "number") {
      pct = Math.max(0, Math.min(100, Math.round(statusInfo.progress * 100)));
    } else if (totalEpochs > 0) {
      pct = Math.max(0, Math.min(100, Math.round((currentEpoch / totalEpochs) * 100)));
    }

    const bar = el("train-progress-bar");
    if (bar) bar.value = pct;
    text("train-progress-pct", `${pct}%`);

    const explanation = run?.phase_explanation
      || statusInfo?.summary
      || (connected
        ? "Dataset inspected. Choose Demo preview or Real AI training to start."
        : "Connect with your classroom password to inspect drawings or run training.");
    text("train-phase-text", explanation);

    text("train-epoch-readout", totalEpochs > 0 ? `Round ${currentEpoch} / ${totalEpochs}` : "—");
    const etaEl = el("train-eta-readout");
    if (etaEl) {
      if (isRunning && currentEpoch >= 1 && totalEpochs > currentEpoch && typeof run?.duration_seconds === "number" && run.duration_seconds > 0) {
        const avgSec = run.duration_seconds / currentEpoch;
        const etaSec = Math.max(1, Math.round(avgSec * (totalEpochs - currentEpoch)));
        etaEl.textContent = `Est. remaining: ~${formatDuration(etaSec)}`;
      } else {
        etaEl.textContent = "";
      }
    }
    const latestEp = latestEpochForRun(run);
    const liveAcc = latestEp ? latestEp.val_accuracy : statusInfo?.val_accuracy;
    text("train-live-acc", formatCleanPct(liveAcc));
    const bestEp = bestEpochForRun(run);
    text("train-best-acc", bestEp ? formatCleanPct(bestEp.val_accuracy) : "—");
  }

  function getTestEvalCounts(run) {
    const testEval = run?.test_evaluation;
    if (!testEval || typeof testEval.accuracy !== "number") return null;
    let count = typeof testEval.sample_count === "number" ? testEval.sample_count : null;
    if (count == null && Array.isArray(testEval.per_class)) {
      const sum = testEval.per_class.reduce((acc, row) => acc + Number(row.support || 0), 0);
      if (sum > 0) count = sum;
    }
    const correct = count != null && count > 0 ? Math.round(testEval.accuracy * count) : null;
    return { acc: testEval.accuracy, count, correct };
  }

  function computeRunReadinessTier(run) {
    if (!run || run.mode !== "real") return "not_ready";
    const t = getTestEvalCounts(run);
    if (!t || !t.count || t.acc < 0.2) return "not_ready";
    if (t.count >= 50 && t.acc >= 0.6 && Boolean(run.model_ready)) return "ready";
    return "experimental";
  }

  function populateVerdictStats(run, bestValAcc, bestEpNum, chance) {
    const statsRow = el("verdict-stats-row");
    const testInfo = getTestEvalCounts(run);
    const hasBest = typeof bestValAcc === "number" && !Number.isNaN(bestValAcc);
    if (!hasBest && !testInfo) {
      if (statsRow) statsRow.hidden = true;
      text("verdict-hero-stat", "—");
      text("verdict-hero-label", "unseen test drawings guessed right");
      text("verdict-chance-stat", "—");
      text("verdict-chance-label", "best check score");
      text("verdict-train-stat", "—");
      text("verdict-train-label", "random guessing across 10 bodies");
      return;
    }

    if (statsRow) statsRow.hidden = false;
    if (testInfo && testInfo.count) {
      text("verdict-hero-stat", `${testInfo.correct} of ${testInfo.count} (${formatCleanPct(testInfo.acc)})`);
      text("verdict-hero-label", testInfo.count < 50
        ? "unseen test drawings (small test set)"
        : "unseen test drawings guessed right");
    } else {
      text("verdict-hero-stat", "Not tested yet");
      text("verdict-hero-label", "unseen test drawings");
    }

    if (hasBest) {
      text("verdict-chance-stat", formatCleanPct(bestValAcc));
      text("verdict-chance-label", bestEpNum ? `best check score (round ${bestEpNum})` : "best check score");
    } else {
      text("verdict-chance-stat", "—");
      text("verdict-chance-label", "best check score");
    }

    text("verdict-train-stat", formatCleanPct(chance));
    text("verdict-train-label", "random guessing across 10 bodies");
  }

  function renderVerdictCard() {
    const card = el("verdict-card");
    const pill = el("verdict-status-pill");
    const adviceEl = el("verdict-advice");
    const modeBadge = el("training-mode-badge");
    const pretrainedBadge = el("training-pretrained-badge");
    const readyBadge = el("training-ready-badge");
    const demoBanner = el("train-demo-banner");
    const warningsBanner = el("train-warnings-banner");
    const notImprovingBanner = el("train-not-improving-banner");
    const errBanner = el("train-error-banner");
    const newRunBtn = el("btn-new-run");
    const toggleSettingsBtn = el("btn-toggle-settings");

    const run = currentRun;
    const numClasses = getNumClasses(run);
    const chance = 1 / numClasses;
    const latestEp = latestEpochForRun(run);
    const bestEp = bestEpochForRun(run);
    const bestValAcc = typeof run?.best_evaluation?.accuracy === "number"
      ? run.best_evaluation.accuracy
      : (typeof bestEp?.val_accuracy === "number" ? bestEp.val_accuracy : statusInfo?.val_accuracy);
    const bestEpNum = run?.best_epoch || bestEp?.epoch || null;
    const liveValAcc = typeof latestEp?.val_accuracy === "number" ? latestEp.val_accuracy : bestValAcc;
    const totalEpochs = plannedTotalEpochs(run);
    const currentEpoch = run ? (run.epochs?.length || 0) : (statusInfo?.epoch ?? 0);

    // Subtle secondary badges
    if (readyBadge) {
      readyBadge.hidden = true;
      readyBadge.textContent = "";
      readyBadge.className = "badge training-pill";
    }
    if (run && connected) {
      const isDemo = run.mode === "demo";
      const runWarnings = Array.isArray(run.environment?.dataset_warnings)
        ? run.environment.dataset_warnings.map((w) => String(w)).filter(Boolean)
        : [];
      if (modeBadge) {
        modeBadge.hidden = false;
        modeBadge.textContent = isDemo ? "Demo preview" : "Real AI training";
        modeBadge.className = `badge training-pill${isDemo ? " is-demo" : ""}`;
      }
      if (pretrainedBadge) {
        if (!isDemo) {
          const usedPretrained = Boolean(run.config?.pretrained);
          const hasPretrainedFallback = !usedPretrained && runWarnings.some((w) => w.toLowerCase().includes("pretrained"));
          pretrainedBadge.hidden = false;
          pretrainedBadge.textContent = usedPretrained
            ? "Pretrained weights"
            : (hasPretrainedFallback ? "From scratch (offline fallback)" : "Trained from scratch");
          pretrainedBadge.className = `badge training-pill${usedPretrained ? " is-ready" : (hasPretrainedFallback ? " is-warn" : "")}`;
        } else {
          pretrainedBadge.hidden = true;
          pretrainedBadge.textContent = "";
          pretrainedBadge.className = "badge training-pill";
        }
      }
      if (demoBanner) {
        demoBanner.hidden = !isDemo;
        demoBanner.textContent = "Demo preview: shows simulated learning curves using your drawing previews. It never replaces the classroom model.";
      }
      if (warningsBanner) {
        warningsBanner.hidden = runWarnings.length === 0;
        warningsBanner.textContent = runWarnings.join(" ");
      }
    } else {
      if (modeBadge) modeBadge.hidden = true;
      if (pretrainedBadge) {
        pretrainedBadge.hidden = true;
        pretrainedBadge.textContent = "";
      }
      if (demoBanner) demoBanner.hidden = true;
      if (warningsBanner) {
        warningsBanner.hidden = true;
        warningsBanner.textContent = "";
      }
    }

    // Muted run label
    if (run && connected) {
      const shortId = formatShortRunId(run.run_id);
      const modeText = run.mode === "real" ? "Real AI" : "Demo preview";
      const pretrainedText = run.mode === "real" ? (run.config?.pretrained ? " · Pretrained" : " · Scratch") : "";
      const epText = totalEpochs > 0 ? ` · ${totalEpochs} ${totalEpochs === 1 ? "round" : "rounds"}` : "";
      const statusText = formatStatusWord(run.state);
      text("verdict-run-label", `Run ${shortId} · ${modeText}${pretrainedText}${epText} · ${statusText}`);
    } else {
      text("verdict-run-label", "");
    }

    // Reset default banners
    if (notImprovingBanner) {
      notImprovingBanner.hidden = true;
      notImprovingBanner.textContent = "The AI is not improving yet. Its guesses are no better than random guessing.";
    }
    if (errBanner) {
      errBanner.hidden = true;
      errBanner.textContent = "";
    }

    // State 1: Not connected
    if (!connected) {
      if (card) card.className = "card verdict-card is-neutral";
      if (pill) {
        pill.className = "verdict-pill is-neutral";
        pill.textContent = "Not connected";
      }
      text("verdict-headline", "Connect to your service to see training");
      populateVerdictStats(null, null, null, chance);
      if (adviceEl) {
        adviceEl.hidden = false;
        adviceEl.textContent = "Enter your classroom password on Student scans first.";
      }
      if (newRunBtn) {
        newRunBtn.disabled = false;
        newRunBtn.textContent = "Connect first";
      }
      if (toggleSettingsBtn) toggleSettingsBtn.disabled = true;
      setSettingsOpen(false);
      renderProgressStrip(null, "idle", false);
      syncTabBadge("not-connected");
      return;
    }

    const activeState = run ? run.state : (statusInfo ? statusInfo.state : "idle");
    const isRunning = activeState === "running";
    const hasErrorState = activeState === "failed" || Boolean(lastApiError && !isRunning);

    if (toggleSettingsBtn) toggleSettingsBtn.disabled = false;

    // State 5: Error
    if (hasErrorState) {
      const errorDetail = run?.error || lastApiError || statusInfo?.summary || "The training service reported an error.";
      if (card) card.className = "card verdict-card is-err";
      if (pill) {
        pill.className = "verdict-pill is-err";
        pill.textContent = "Problem";
      }
      text(
        "verdict-headline",
        activeState === "failed" ? "Training stopped with a problem" : "Could not reach training status"
      );
      populateVerdictStats(run, bestValAcc, bestEpNum, chance);
      if (adviceEl) {
        adviceEl.hidden = false;
        adviceEl.textContent = "Review the error details below and your training settings, then try starting a new run.";
      }
      if (errBanner) {
        errBanner.hidden = false;
        errBanner.textContent = errorDetail;
      }
      if (newRunBtn) {
        newRunBtn.disabled = startingOrStopping;
        newRunBtn.textContent = "Start a new run";
      }
      renderProgressStrip(run, "failed", false);
      syncTabBadge("error");
      return;
    }

    // State 2: Running
    if (isRunning) {
      if (card) card.className = "card verdict-card is-running";
      if (pill) {
        pill.className = "verdict-pill is-running";
        pill.textContent = totalEpochs > 0
          ? `Training · round ${currentEpoch} of ${totalEpochs}`
          : "Training";
      }
      const learningAboveChance = typeof liveValAcc === "number" && liveValAcc > chance + 0.05;
      text("verdict-headline", learningAboveChance ? "The AI is learning" : "Still warming up");
      populateVerdictStats(run, bestValAcc, bestEpNum, chance);
      if (adviceEl) {
        adviceEl.hidden = true;
        adviceEl.textContent = "";
      }
      if (newRunBtn) {
        newRunBtn.disabled = true;
        newRunBtn.textContent = "Start a new run";
      }
      if (notImprovingBanner) {
        notImprovingBanner.hidden = !isStuckAtChance(run);
      }
      renderProgressStrip(run, "running", false);
      syncTabBadge("running");
      return;
    }

    // Connected, Idle (no runs yet)
    if (!run || activeState === "idle") {
      if (card) card.className = "card verdict-card is-neutral";
      if (pill) {
        pill.className = "verdict-pill is-neutral";
        pill.textContent = "No runs yet";
      }
      text("verdict-headline", "Start a run to train the AI");
      populateVerdictStats(null, null, null, chance);
      if (adviceEl) {
        adviceEl.hidden = false;
        adviceEl.textContent = "Choose Demo preview or Real AI training in Training settings to begin.";
      }
      if (newRunBtn) {
        newRunBtn.disabled = startingOrStopping;
        newRunBtn.textContent = "Start a new run";
      }
      renderProgressStrip(null, "idle", false);
      syncTabBadge("idle");
      return;
    }

    // Stopped / Cancelled early
    if (activeState === "cancelled") {
      if (card) card.className = "card verdict-card is-warn";
      if (pill) {
        pill.className = "verdict-pill is-warn";
        pill.textContent = "Stopped · not ready for class";
      }
      text("verdict-headline", "Training was stopped early");
      populateVerdictStats(run, bestValAcc, bestEpNum, chance);
      if (adviceEl) {
        adviceEl.hidden = false;
        adviceEl.textContent = "Start a new run when you are ready to train again.";
      }
      if (newRunBtn) {
        newRunBtn.disabled = startingOrStopping;
        newRunBtn.textContent = "Start a new run";
      }
      renderProgressStrip(run, "cancelled", false);
      syncTabBadge("not-ready");
      return;
    }

    // Demo run never shows "Ready"
    if (run.mode === "demo") {
      if (card) card.className = "card verdict-card is-neutral";
      if (pill) {
        pill.className = "verdict-pill is-neutral";
        pill.textContent = "Demo preview finished (not a real model)";
      }
      text("verdict-headline", "Demo preview complete");
      populateVerdictStats(run, bestValAcc, bestEpNum, chance);
      if (adviceEl) {
        adviceEl.hidden = false;
        adviceEl.textContent = "Simulated example only. Switch to Real AI training to build a real model.";
      }
      if (newRunBtn) {
        newRunBtn.disabled = startingOrStopping;
        newRunBtn.textContent = "Start a new run";
      }
      renderProgressStrip(run, "completed", false);
      syncTabBadge("idle");
      return;
    }

    // Real completed run: Decision 8 readiness tiers
    const tier = computeRunReadinessTier(run);
    const earlyNote = run.early_stopped
      ? ` Stopped early at round ${run.stopped_epoch} because check loss stopped improving (kept best model from round ${run.best_epoch}).`
      : "";
    if (tier === "ready") {
      if (card) card.className = "card verdict-card is-ok";
      if (pill) {
        pill.className = "verdict-pill is-ok";
        pill.textContent = "Ready";
      }
      text("verdict-headline", "Suggestions are usually right, and you still review every scan");
      populateVerdictStats(run, bestValAcc, bestEpNum, chance);
      if (adviceEl) {
        adviceEl.hidden = !earlyNote;
        adviceEl.textContent = earlyNote.trim();
      }
      if (newRunBtn) {
        newRunBtn.disabled = startingOrStopping;
        newRunBtn.textContent = "Start a new run";
      }
      renderProgressStrip(run, "completed", true);
      syncTabBadge("ready");
      return;
    }

    if (tier === "experimental") {
      if (card) card.className = "card verdict-card is-warn";
      if (pill) {
        pill.className = "verdict-pill is-warn";
        pill.textContent = "Experimental";
      }
      text("verdict-headline", "Expect to correct many scans");
      populateVerdictStats(run, bestValAcc, bestEpNum, chance);
      if (adviceEl) {
        adviceEl.hidden = false;
        adviceEl.textContent = `This model needs at least 50 unseen test drawings at 60%+ accuracy to reach Ready.${earlyNote}`;
      }
      if (newRunBtn) {
        newRunBtn.disabled = startingOrStopping;
        newRunBtn.textContent = "Start a new run";
      }
      renderProgressStrip(run, "completed", false);
      syncTabBadge("not-ready");
      return;
    }

    // Not ready
    const stuck = isStuckAtChance(run);
    if (card) card.className = "card verdict-card is-warn";
    if (pill) {
      pill.className = "verdict-pill is-warn";
      pill.textContent = "Not ready";
    }
    text("verdict-headline", stuck ? "The AI is not learning yet" : "Use Demo mode or review every scan yourself");
    populateVerdictStats(run, bestValAcc, bestEpNum, chance);
    if (adviceEl) {
      adviceEl.hidden = false;
      adviceEl.textContent = `Collect more varied drawings across all 10 Solar System bodies, then start a new run.${earlyNote}`;
    }
    if (notImprovingBanner) {
      notImprovingBanner.hidden = !stuck;
    }
    if (newRunBtn) {
      newRunBtn.disabled = startingOrStopping;
      newRunBtn.textContent = "Start a new run";
    }
    renderProgressStrip(run, "completed", false);
    syncTabBadge("not-ready");
  }

  function renderStage() {
    const run = currentRun;
    const epochs = Array.isArray(run?.epochs) ? run.epochs : [];
    const tracked = Array.isArray(run?.tracked_samples) ? run.tracked_samples.slice(0, 10) : [];
    const scrubber = el("epoch-scrubber");
    const playBtn = el("scrubber-play");
    const followWrap = el("scrubber-follow-wrap");
    const metricsEl = el("scrubber-metrics");
    const emptyEl = el("tracked-empty");
    const galleryEl = el("tracked-gallery");

    const isLiveRun = Boolean(statusInfo && statusInfo.state === "running" && run && statusInfo.run_id === run.run_id);
    if (followWrap) followWrap.hidden = !isLiveRun;

    if (!epochs.length || !tracked.length) {
      if (scrubber) {
        scrubber.disabled = true;
        scrubber.min = "1";
        scrubber.max = "1";
        scrubber.value = "1";
      }
      if (playBtn) playBtn.disabled = true;
      stopPlayback();
      const planned = plannedTotalEpochs(run);
      text("scrubber-epoch-label", planned > 0 ? `Epoch 0 of ${planned}` : "Epoch 0 of 0");
      if (metricsEl) {
        metricsEl.hidden = true;
        metricsEl.textContent = "";
      }
      if (emptyEl) emptyEl.hidden = false;
      if (galleryEl) galleryEl.hidden = true;
      const barEl = el("stage-planet-bar");
      if (barEl) barEl.replaceChildren();
      const top3El = el("stage-top3");
      if (top3El) top3El.replaceChildren();
      return;
    }

    if (followLive && isLiveRun) {
      scrubEpoch = epochs.length;
    } else {
      scrubEpoch = Math.max(1, Math.min(epochs.length, scrubEpoch));
    }

    if (scrubber) {
      scrubber.disabled = false;
      scrubber.min = "1";
      scrubber.max = String(epochs.length);
      scrubber.value = String(scrubEpoch);
    }
    if (playBtn) {
      playBtn.disabled = epochs.length < 2;
    }
    updatePlayButtonLabel();

    const ep = epochs[scrubEpoch - 1];
    const totalEpochs = Math.max(epochs.length, plannedTotalEpochs(run) || epochs.length);
    text("scrubber-epoch-label", `Round ${ep.epoch} of ${totalEpochs}`);
    if (scrubber) {
      scrubber.setAttribute("aria-valuetext", `Round ${ep.epoch} of ${totalEpochs}, check score ${formatCleanPct(ep.val_accuracy)}`);
    }
    if (metricsEl) {
      metricsEl.hidden = false;
      metricsEl.textContent = `Check drawings: ${formatCleanPct(ep.val_accuracy)} · Learn drawings: ${formatCleanPct(ep.train_accuracy)}`;
    }

    const predBySample = new Map();
    for (const sp of ep.sample_predictions || []) {
      predBySample.set(sp.sample_id, sp);
    }

    const summary = getSummary(run);
    if (!selectedSampleId || !tracked.some((s) => s.sample_id === selectedSampleId)) {
      selectedSampleId = tracked[0].sample_id;
    }
    const selectedSample = tracked.find((s) => s.sample_id === selectedSampleId) || tracked[0];
    const selectedPred = predBySample.get(selectedSample.sample_id) || null;
    const trueName = selectedSample.display_name || planetLabel(selectedSample.true_label, summary);

    // Left: single drawing image + caption
    const img = el("stage-drawing-img");
    if (img) {
      img.alt = `Student drawing of ${trueName}`;
      const src = thumbSrc(selectedSample.thumbnail);
      if (src) img.src = src;
      else img.removeAttribute("src");
    }
    const captionEl = el("stage-drawing-caption");
    if (captionEl) {
      const strong = document.createElement("strong");
      strong.textContent = trueName;
      captionEl.replaceChildren(document.createTextNode("Student drawing · "), strong);
    }

    // Right: top-3 heading, bars, and honest callout
    text("stage-guesses-heading", `AI's top guesses at epoch ${ep.epoch}`);
    const top3List = el("stage-top3");
    const top3Items = Array.isArray(selectedPred?.top3) ? selectedPred.top3.slice(0, 3) : [];
    if (top3List) {
      top3List.replaceChildren(...top3Items.map((item) => {
        const li = document.createElement("li");
        li.className = `conf-row${item.label === selectedSample.true_label ? " is-true" : ""}`;

        const lbl = document.createElement("span");
        lbl.className = "conf-label";
        lbl.textContent = planetLabel(item.label, summary);

        const bar = document.createElement("progress");
        bar.className = "conf-progress";
        bar.max = 100;
        bar.value = Math.round((item.confidence || 0) * 100);

        const pctSpan = document.createElement("span");
        pctSpan.className = "conf-pct";
        pctSpan.textContent = formatCleanPct(item.confidence);

        li.append(lbl, bar, pctSpan);
        return li;
      }));
    }

    const callout = el("stage-callout");
    if (callout) {
      if (!selectedPred) {
        callout.className = "notice stage-callout";
        callout.textContent = "No prediction recorded for this epoch.";
      } else if (selectedPred.correct) {
        callout.className = "notice success stage-callout";
        const strongTrue = document.createElement("strong");
        strongTrue.textContent = trueName;
        callout.replaceChildren(
          document.createTextNode("Correct answer: "),
          strongTrue,
          document.createTextNode(`. The AI guessed it right at ${formatCleanPct(selectedPred.confidence)}.`)
        );
      } else {
        callout.className = "notice warning stage-callout";
        const predName = planetLabel(selectedPred.predicted_label, summary);
        const equallyUnsure = top3Items.length >= 2 && (top3Items[0].confidence - top3Items[1].confidence) <= 0.025;
        const strongTrue = document.createElement("strong");
        strongTrue.textContent = trueName;
        const strongPred = document.createElement("strong");
        strongPred.textContent = predName;
        callout.replaceChildren(
          document.createTextNode("Correct answer: "),
          strongTrue,
          document.createTextNode(". The AI said "),
          strongPred,
          document.createTextNode(equallyUnsure ? ", and it is equally unsure about every planet." : ".")
        );
      }
    }

    // Bottom: 10 planet selector buttons (colour + icon + sr-only status text)
    const planetBar = el("stage-planet-bar");
    if (planetBar) {
      const hadFocusInside = planetBar.contains(document.activeElement);
      let focusedBtn = null;
      const buttons = tracked.map((sample) => {
        const pred = predBySample.get(sample.sample_id);
        const isCorrect = Boolean(pred && pred.correct);
        const isSelected = sample.sample_id === selectedSample.sample_id;
        const name = sample.display_name || planetLabel(sample.true_label, summary);

        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `planet-btn ${isCorrect ? "is-correct" : "is-wrong"}${isSelected ? " is-selected" : ""}`;
        btn.setAttribute("aria-pressed", String(isSelected));

        const icon = document.createElement("span");
        icon.className = "planet-btn-icon";
        icon.setAttribute("aria-hidden", "true");
        icon.textContent = isCorrect ? "✓" : "✗";

        const labelSpan = document.createElement("span");
        labelSpan.className = "planet-btn-name";
        labelSpan.textContent = name;

        const srStatus = document.createElement("span");
        srStatus.className = "sr-only";
        srStatus.textContent = isCorrect ? " (correct)" : " (wrong)";

        btn.append(icon, labelSpan, srStatus);
        btn.addEventListener("click", () => {
          selectedSampleId = sample.sample_id;
          renderStage();
        });
        if (isSelected) focusedBtn = btn;
        return btn;
      });
      planetBar.replaceChildren(...buttons);
      if (hadFocusInside && focusedBtn) {
        focusedBtn.focus();
      }
    }

    if (emptyEl) emptyEl.hidden = true;
    if (galleryEl) galleryEl.hidden = false;
  }

  function renderEpochGrid() {
    const grid = el("epoch-grid");
    if (!grid) return;
    const run = currentRun;
    const epochs = Array.isArray(run?.epochs) ? run.epochs : [];
    const tracked = Array.isArray(run?.tracked_samples) ? run.tracked_samples.slice(0, 10) : [];

    if (!epochs.length || !tracked.length) {
      grid.className = "epoch-grid";
      grid.replaceChildren();
      grid.setAttribute("aria-label", "No rounds recorded yet.");
      text("epoch-grid-summary", "Start or select a run to see which drawings the AI got right in each round.");
      return;
    }

    const totalEpochs = Math.max(epochs.length, plannedTotalEpochs(run) || epochs.length);
    grid.className = totalEpochs > 30 ? "epoch-grid is-scrollable" : "epoch-grid";
    const summary = getSummary(run);
    const predMaps = epochs.map((ep) => {
      const m = new Map();
      for (const sp of ep.sample_predictions || []) {
        m.set(sp.sample_id, sp);
      }
      return m;
    });

    let filledCount = 0;
    const totalCells = tracked.length * totalEpochs;
    const frag = document.createDocumentFragment();

    for (const sample of tracked) {
      const row = document.createElement("div");
      row.className = "epoch-grid-row";

      const label = document.createElement("span");
      label.className = "epoch-grid-label";
      const sampleName = sample.display_name || planetLabel(sample.true_label, summary);
      label.textContent = sampleName;

      const cellsWrap = document.createElement("div");
      cellsWrap.className = "epoch-grid-cells";

      for (let e = 1; e <= totalEpochs; e++) {
        const cell = document.createElement("span");
        const epObj = epochs[e - 1] || null;
        let stateCls = "is-pending";
        let stateLabel = "pending";
        if (epObj) {
          const pred = predMaps[e - 1].get(sample.sample_id);
          if (pred && pred.correct) {
            stateCls = "is-correct";
            stateLabel = "correct";
            filledCount++;
          } else {
            stateCls = "is-wrong";
            stateLabel = "wrong";
          }
        }
        const currentCls = e === scrubEpoch ? " is-current" : "";
        cell.className = `epoch-cell ${stateCls}${currentCls}`;
        cell.title = `${sampleName} · Epoch ${e}: ${stateLabel}`;
        cellsWrap.append(cell);
      }

      row.append(label, cellsWrap);
      frag.append(row);
    }

    // Bottom axis row: first (1), middle, last (totalEpochs)
    const axisRow = document.createElement("div");
    axisRow.className = "epoch-grid-axis";
    axisRow.setAttribute("aria-hidden", "true");

    const axisSpacer = document.createElement("span");
    axisSpacer.className = "epoch-grid-label";

    const axisLabels = document.createElement("div");
    axisLabels.className = "epoch-grid-axis-labels";

    const firstLbl = document.createElement("span");
    firstLbl.textContent = "1";
    axisLabels.append(firstLbl);

    if (totalEpochs >= 3) {
      const midLbl = document.createElement("span");
      midLbl.textContent = String(Math.round((1 + totalEpochs) / 2));
      axisLabels.append(midLbl);
    }
    if (totalEpochs >= 2) {
      const lastLbl = document.createElement("span");
      lastLbl.textContent = String(totalEpochs);
      axisLabels.append(lastLbl);
    }

    axisRow.append(axisSpacer, axisLabels);
    frag.append(axisRow);

    grid.replaceChildren(frag);

    const ratio = totalCells > 0 ? filledCount / totalCells : 0;
    const summaryText = ratio < 0.25
      ? `Only ${filledCount} of ${totalCells} squares are filled.`
      : `${filledCount} of ${totalCells} squares are filled.`;
    text("epoch-grid-summary", summaryText);
    grid.setAttribute(
      "aria-label",
      `Epoch-by-epoch learning grid across ${tracked.length} planets and ${totalEpochs} epochs. ${summaryText}`
    );
  }

  function renderClassroomAccuracyChart() {
    const svg = el("classroom-acc-svg");
    if (!svg) return;
    const run = currentRun;
    const epochs = Array.isArray(run?.epochs) ? run.epochs : [];

    const W = 520;
    const H = 240;
    const pad = { left: 48, right: 20, top: 20, bottom: 34 };
    const plotW = W - pad.left - pad.right;
    const plotH = H - pad.top - pad.bottom;

    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

    if (!epochs.length) {
      const emptyMsg = createSvgElement(svg, "text", {
        x: W / 2,
        y: H / 2,
        "text-anchor": "middle",
        "dominant-baseline": "middle",
        "font-size": 13,
        class: "acc-axis-label",
      });
      emptyMsg.textContent = "Accuracy appears after epoch 1 finishes.";
      svg.replaceChildren(emptyMsg);
      svg.setAttribute("aria-label", "Accuracy over time chart. No epochs recorded yet.");
      text("accuracy-best-callout", "Best: —");
      text("classroom-acc-summary", "Accuracy on check drawings and practice drawings will appear after epoch 1 finishes.");
      return;
    }

    const numClasses = getNumClasses(run);
    const chance = 1 / numClasses;
    const chancePct = formatCleanPct(chance);
    const totalX = Math.max(epochs.length, plannedTotalEpochs(run) || epochs.length);

    const yMax = 1.0;

    const xForEpoch = (epNum) => {
      if (totalX <= 1) return pad.left + plotW / 2;
      return pad.left + ((epNum - 1) / (totalX - 1)) * plotW;
    };
    const yForVal = (v) => {
      const clamped = Math.max(0, Math.min(yMax, v));
      return pad.top + plotH - (clamped / yMax) * plotH;
    };

    const nodes = [];

    // Horizontal grid lines and Y-axis ticks (13px font)
    const ySteps = 4;
    for (let i = 0; i <= ySteps; i++) {
      const val = (i / ySteps) * yMax;
      const y = yForVal(val);
      nodes.push(createSvgElement(svg, "line", {
        x1: pad.left,
        y1: y.toFixed(1),
        x2: pad.left + plotW,
        y2: y.toFixed(1),
        class: "acc-grid-line",
      }));
      const lbl = createSvgElement(svg, "text", {
        x: pad.left - 8,
        y: y.toFixed(1),
        "text-anchor": "end",
        "dominant-baseline": "middle",
        "font-size": 13,
        class: "acc-axis-label",
      });
      lbl.textContent = `${Math.round(val * 100)}%`;
      nodes.push(lbl);
    }

    // X-axis epoch labels (13px font)
    const xStep = Math.max(1, Math.ceil(totalX / 5));
    const xTicks = [];
    for (let e = 1; e <= totalX; e += xStep) {
      xTicks.push(e);
    }
    if (totalX > 1 && xTicks[xTicks.length - 1] !== totalX) {
      if (totalX - xTicks[xTicks.length - 1] < xStep / 2 && xTicks.length > 1) {
        xTicks[xTicks.length - 1] = totalX;
      } else {
        xTicks.push(totalX);
      }
    }
    for (const tickEp of xTicks) {
      const x = xForEpoch(tickEp);
      const xLbl = createSvgElement(svg, "text", {
        x: x.toFixed(1),
        y: H - 10,
        "text-anchor": "middle",
        "font-size": 13,
        class: "acc-axis-label",
      });
      xLbl.textContent = String(tickEp);
      nodes.push(xLbl);
    }

    // Random guessing reference line
    const chanceY = yForVal(chance);
    nodes.push(createSvgElement(svg, "line", {
      x1: pad.left,
      y1: chanceY.toFixed(1),
      x2: pad.left + plotW,
      y2: chanceY.toFixed(1),
      "stroke-dasharray": "5 4",
      class: "acc-chance-line",
    }));
    const rightTail = epochs.slice(Math.floor(epochs.length * 0.5));
    const labelCollidesAbove = rightTail.some((ep) => {
      for (const v of [ep.val_accuracy, ep.train_accuracy]) {
        if (typeof v !== "number" || !Number.isFinite(v)) continue;
        const py = yForVal(v);
        if (py >= chanceY - 26 && py <= chanceY + 4) return true;
      }
      return false;
    });
    let chanceLabelY = chanceY - 7;
    if (chanceLabelY < pad.top + 14 || (labelCollidesAbove && chanceY + 17 <= pad.top + plotH - 2)) {
      chanceLabelY = chanceY + 17;
    }
    const chanceText = createSvgElement(svg, "text", {
      x: pad.left + plotW - 2,
      y: chanceLabelY.toFixed(1),
      "text-anchor": "end",
      "font-size": 13,
      class: "acc-chance-label",
    });
    chanceText.textContent = `Random guessing (${chancePct})`;
    nodes.push(chanceText);

    // Practice drawings line (train_accuracy, dashed, square end marker)
    const trainPts = epochs
      .filter((ep) => typeof ep.train_accuracy === "number" && Number.isFinite(ep.train_accuracy))
      .map((ep) => ({ x: xForEpoch(ep.epoch), y: yForVal(ep.train_accuracy), ep }));
    if (trainPts.length) {
      if (trainPts.length >= 2) {
        const d = trainPts
          .map((p, idx) => `${idx === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
          .join(" ");
        nodes.push(createSvgElement(svg, "path", {
          d,
          fill: "none",
          "stroke-dasharray": "6 4",
          class: "acc-line-train",
        }));
      }
      const lastTrain = trainPts[trainPts.length - 1];
      nodes.push(createSvgElement(svg, "rect", {
        x: (lastTrain.x - 4).toFixed(1),
        y: (lastTrain.y - 4).toFixed(1),
        width: 8,
        height: 8,
        class: "acc-marker-train",
      }));
    }

    // Check drawings line (val_accuracy, solid, circle end marker)
    const valPts = epochs
      .filter((ep) => typeof ep.val_accuracy === "number" && Number.isFinite(ep.val_accuracy))
      .map((ep) => ({ x: xForEpoch(ep.epoch), y: yForVal(ep.val_accuracy), ep }));
    if (valPts.length) {
      if (valPts.length >= 2) {
        const d = valPts
          .map((p, idx) => `${idx === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
          .join(" ");
        nodes.push(createSvgElement(svg, "path", {
          d,
          fill: "none",
          class: "acc-line-val",
        }));
      }
      const lastVal = valPts[valPts.length - 1];
      nodes.push(createSvgElement(svg, "circle", {
        cx: lastVal.x.toFixed(1),
        cy: lastVal.y.toFixed(1),
        r: 4.5,
        class: "acc-marker-val",
      }));

      // Active scrubbed epoch ring
      const activePt = valPts.find((p) => p.ep.epoch === scrubEpoch);
      if (activePt) {
        nodes.push(createSvgElement(svg, "circle", {
          cx: activePt.x.toFixed(1),
          cy: activePt.y.toFixed(1),
          r: 7,
          fill: "none",
          class: "acc-line-val",
        }));
      }
    }

    svg.replaceChildren(...nodes);

    const best = bestEpochForRun(run);
    const latest = epochs[epochs.length - 1];
    text("accuracy-best-callout", best ? `Best: ${formatCleanPct(best.val_accuracy)} (epoch ${best.epoch})` : "Best: —");
    const summaryStr = `Epoch ${latest.epoch} of ${totalX}: ${formatCleanPct(latest.val_accuracy)} on check drawings, ${formatCleanPct(latest.train_accuracy)} on practice drawings. Random guessing is ${chancePct}.`;
    text("classroom-acc-summary", summaryStr);
    svg.setAttribute("aria-label", `Accuracy over time chart. ${summaryStr}`);
  }

  function prepareCanvas(canvas, logicalHeight) {
    const parentWidth = canvas.parentElement ? canvas.parentElement.clientWidth - 16 : 560;
    const width = Math.max(280, parentWidth > 60 ? parentWidth : 560);
    const height = logicalHeight;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, width, height };
  }

  function renderDeveloperDatasetCanvas() {
    const summary = getSummary(currentRun);
    const canvas = el("dataset-balance-canvas");
    const listEl = el("dataset-balance-list");

    if (!summary || !Array.isArray(summary.per_class) || !summary.per_class.length) {
      if (listEl) listEl.replaceChildren();
      if (canvas) {
        const { ctx, width, height } = prepareCanvas(canvas, 240);
        ctx.fillStyle = tokenColor("--solaria-chart-bg", "#EEF1F8");
        ctx.fillRect(0, 0, width, height);
        ctx.fillStyle = tokenColor("--solaria-chart-axis", "#384056");
        ctx.font = "600 13px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("Dataset split bars load once connected.", width / 2, height / 2);
      }
      return;
    }

    const rows = summary.per_class;
    if (listEl) {
      listEl.replaceChildren(...rows.map((row) => {
        const li = document.createElement("li");
        li.textContent = `${row.display_name || planetLabel(row.label, summary)}: ${row.train} train, ${row.val} val, ${row.test} test (${row.total} total)`;
        return li;
      }));
    }

    if (!canvas) return;
    const rowHeight = 24;
    const canvasHeight = Math.max(200, rows.length * rowHeight + 16);
    const { ctx, width, height } = prepareCanvas(canvas, canvasHeight);
    const bg = tokenColor("--solaria-chart-bg", "#EEF1F8");
    const axisColor = tokenColor("--solaria-chart-axis", "#384056");
    const trainColor = tokenColor("--solaria-split-train", "#136B82");
    const valColor = tokenColor("--solaria-split-val", "#186E4C");
    const testColor = tokenColor("--solaria-split-test", "#555E74");

    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, width, height);

    const labelW = 92;
    const countW = 72;
    const barMaxW = Math.max(60, width - labelW - countW - 14);
    const maxTotal = Math.max(1, ...rows.map((r) => Number(r.total || (r.train + r.val + r.test) || 1)));

    ctx.font = "600 13px system-ui, sans-serif";
    ctx.textBaseline = "middle";

    rows.forEach((row, idx) => {
      const y = 8 + idx * rowHeight;
      const barY = y + 4;
      const barH = 14;

      ctx.fillStyle = axisColor;
      ctx.textAlign = "left";
      ctx.fillText(row.display_name || planetLabel(row.label, summary), 6, y + rowHeight / 2);

      let cursorX = labelW;
      const segments = [
        { val: Number(row.train || 0), color: trainColor },
        { val: Number(row.val || 0), color: valColor },
        { val: Number(row.test || 0), color: testColor },
      ];
      for (const seg of segments) {
        if (seg.val <= 0) continue;
        const w = Math.max(2, (seg.val / maxTotal) * barMaxW);
        ctx.fillStyle = seg.color;
        ctx.fillRect(cursorX, barY, w, barH);
        cursorX += w;
      }

      ctx.fillStyle = axisColor;
      ctx.textAlign = "right";
      ctx.fillText(`${row.train}/${row.val}/${row.test}`, width - 6, y + rowHeight / 2);
    });
  }

  function renderDatasetBalance() {
    const summary = getSummary(currentRun);
    const badge = el("dataset-balance-badge");
    const totalsEl = el("dataset-split-totals");
    const splitSvg = el("dataset-split-bar");
    const smallWarn = el("dataset-small-warning");

    if (!summary || !Array.isArray(summary.per_class) || !summary.per_class.length) {
      if (badge) {
        badge.textContent = "No dataset";
        badge.className = "badge";
      }
      text("dataset-stat-train", "—");
      text("dataset-stat-val", "—");
      text("dataset-stat-test", "—");
      if (splitSvg) {
        splitSvg.replaceChildren();
        splitSvg.setAttribute("aria-label", "No dataset loaded yet");
      }
      if (totalsEl) {
        totalsEl.replaceChildren(document.createTextNode("Connect to view how your drawings are split."));
      }
      if (smallWarn) {
        smallWarn.hidden = true;
        smallWarn.textContent = "";
      }
      text("dataset-balance-note", "Connect to inspect how student drawings are split across learning, checking, and final testing.");
      renderDeveloperDatasetCanvas();
      return;
    }

    const statusMap = {
      balanced: { label: "Even across planets", cls: "badge" },
      mild_imbalance: { label: "Mild imbalance", cls: "badge training-pill is-demo" },
      severe_imbalance: { label: "Needs more drawings", cls: "badge training-header-badge is-err" },
    };
    const badgeInfo = statusMap[summary.balance_status] || { label: summary.balance_status || "Inspected", cls: "badge" };
    if (badge) {
      badge.textContent = badgeInfo.label;
      badge.className = badgeInfo.cls;
    }

    const splits = summary.splits || { train: 0, val: 0, test: 0 };
    const trainCount = Number(splits.train || 0);
    const valCount = Number(splits.val || 0);
    const testCount = Number(splits.test || 0);
    const totalCount = trainCount + valCount + testCount;

    text("dataset-stat-train", String(trainCount));
    text("dataset-stat-val", String(valCount));
    text("dataset-stat-test", String(testCount));

    if (splitSvg) {
      splitSvg.setAttribute("viewBox", "0 0 300 20");
      splitSvg.setAttribute("preserveAspectRatio", "none");
      if (totalCount > 0) {
        const wTrain = (trainCount / totalCount) * 300;
        const wVal = (valCount / totalCount) * 300;
        const wTest = Math.max(0, 300 - wTrain - wVal);
        const segs = [];
        if (wTrain > 0) {
          segs.push(createSvgElement(splitSvg, "rect", {
            x: 0,
            y: 0,
            width: wTrain.toFixed(2),
            height: 20,
            class: "split-seg-train",
          }));
        }
        if (wVal > 0) {
          segs.push(createSvgElement(splitSvg, "rect", {
            x: wTrain.toFixed(2),
            y: 0,
            width: wVal.toFixed(2),
            height: 20,
            class: "split-seg-val",
          }));
        }
        if (wTest > 0) {
          segs.push(createSvgElement(splitSvg, "rect", {
            x: (wTrain + wVal).toFixed(2),
            y: 0,
            width: wTest.toFixed(2),
            height: 20,
            class: "split-seg-test",
          }));
        }
        splitSvg.replaceChildren(...segs);
        splitSvg.setAttribute(
          "aria-label",
          `Dataset split bar: ${trainCount} drawings to learn from, ${valCount} to check with, ${testCount} to test at the end.`
        );
      } else {
        splitSvg.replaceChildren();
        splitSvg.setAttribute("aria-label", "No drawings in dataset");
      }
    }

    if (totalsEl) {
      const makeChip = (dotCls, labelText) => {
        const span = document.createElement("span");
        span.className = "split-chip";
        const dot = document.createElement("span");
        dot.className = `split-dot ${dotCls}`;
        span.append(dot, document.createTextNode(labelText));
        return span;
      };
      totalsEl.replaceChildren(
        makeChip("split-dot-train", `Learn: ${trainCount}`),
        makeChip("split-dot-val", `Check: ${valCount}`),
        makeChip("split-dot-test", `Test: ${testCount}`),
        document.createTextNode(`Total: ${summary.total_images ?? totalCount}`)
      );
    }

    // Plain-language small-set note when valCount < SMALL_VAL_SET_THRESHOLD
    if (smallWarn) {
      if (valCount > 0 && valCount < SMALL_VAL_SET_THRESHOLD) {
        const trainPerClass = summary.per_class.map((r) => Number(r.train || 0));
        const minTrain = Math.min(...trainPerClass);
        const maxTrain = Math.max(...trainPerClass);
        const stepPts = Math.round((100 / valCount) * 10) / 10;
        const perPlanetPhrase = minTrain === maxTrain
          ? `Each planet has only ${minTrain} drawings to learn from.`
          : `Each planet has only ${minTrain} to ${maxTrain} drawings to learn from.`;
        smallWarn.textContent = `${perPlanetPhrase} With ${valCount} check drawings, each one moves accuracy by ${stepPts} points, so results can jump around.`;
        smallWarn.hidden = false;
      } else {
        smallWarn.hidden = true;
        smallWarn.textContent = "";
      }
    }

    text(
      "dataset-balance-note",
      `${summary.balance_note || `${summary.total_images ?? totalCount} total drawings across ${summary.per_class.length} bodies.`} Drawings are split by image, not by student, so scores on small sets can look higher than on new students.`
    );

    renderDeveloperDatasetCanvas();
  }

  function normalizeAugExamples(examples, summary) {
    if (!Array.isArray(examples)) return [];
    return examples.slice(0, 4).map((item) => {
      const label = item.label || item.class_id || "";
      const title = item.display_name || planetLabel(label, summary);
      const origThumb = item.original?.thumbnail || item.original_thumbnail || (item.original?.base64 ? item.original : null);
      const rawVariants = item.variants || item.augmented || item.copies || item.examples || [];
      const variants = rawVariants.slice(0, 3).map((v) => ({
        thumbnail: v.thumbnail || v.image || (v.base64 ? v : null),
        caption: v.caption || v.description || v.label || "Practice copy",
      }));
      return { label, title, origThumb, variants };
    });
  }

  function buildHowStepImageFrame(thumb, altText, extraFrameClass = "") {
    const frame = document.createElement("div");
    frame.className = extraFrameClass ? `how-step-frame ${extraFrameClass}` : "how-step-frame";
    const src = thumbSrc(thumb);
    if (src) {
      const img = document.createElement("img");
      img.alt = altText;
      img.src = src;
      frame.append(img);
    } else {
      const placeholder = document.createElement("span");
      placeholder.className = "how-step-placeholder muted small";
      placeholder.textContent = connected ? "No drawing preview available" : "Connect to view a student drawing";
      frame.append(placeholder);
    }
    return frame;
  }

  function renderPreprocessingAndAugmentations() {
    const summary = getSummary(currentRun);
    const howSamples = Array.isArray(summary?.how_it_works_samples) ? summary.how_it_works_samples : [];
    const augList = normalizeAugExamples(summary?.augmentation_examples, summary);
    const tracked = Array.isArray(currentRun?.tracked_samples) ? currentRun.tracked_samples : [];

    const bodySelect = el("how-body-select");
    if (bodySelect) {
      if (!howSamples.length) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = connected ? "No drawing samples available" : "Connect to choose a drawing";
        bodySelect.replaceChildren(opt);
        bodySelect.disabled = true;
      } else {
        bodySelect.replaceChildren(...howSamples.map((item) => {
          const opt = document.createElement("option");
          opt.value = item.sample_id;
          opt.textContent = item.display_name || planetLabel(item.label, summary);
          return opt;
        }));
        if (!selectedHowSampleId || !howSamples.some((s) => s.sample_id === selectedHowSampleId)) {
          selectedHowSampleId = howSamples[0].sample_id;
        }
        bodySelect.value = selectedHowSampleId;
        bodySelect.disabled = false;
      }
    }

    const chosenHow = howSamples.find((s) => s.sample_id === selectedHowSampleId) || howSamples[0] || null;
    const primaryAug = augList[0] || null;
    const origThumb = chosenHow?.original_thumb || primaryAug?.origThumb || null;
    const cleanedThumb = chosenHow?.cleaned_thumb || null;
    const input224Thumb = chosenHow?.input_224_thumb || null;
    const augThumbs = Array.isArray(chosenHow?.augmented_thumbs) ? chosenHow.augmented_thumbs : [];
    const variant0Thumb = augThumbs[0]?.thumbnail || primaryAug?.variants?.[0]?.thumbnail || null;
    const sampleTitle = chosenHow?.display_name
      || (chosenHow ? planetLabel(chosenHow.label, summary) : (primaryAug?.title || "Solar System body"));

    // Match Step 5 prediction strictly to the exact same drawing (sample_id)
    const latestEp = latestEpochForRun(currentRun);
    let step5Pred = null;
    if (chosenHow && latestEp && Array.isArray(latestEp.sample_predictions)) {
      step5Pred = latestEp.sample_predictions.find((p) => p.sample_id === chosenHow.sample_id) || null;
    }

    const stepDefs = [
      {
        heading: "1. Original",
        buildFrame: () => buildHowStepImageFrame(origThumb, `Original student drawing of ${sampleTitle}`),
        desc: "Raw drawing photo rotated upright.",
      },
      {
        heading: "2. Cleaned",
        buildFrame: () => buildHowStepImageFrame(cleanedThumb, `Cleaned drawing of ${sampleTitle}`),
        desc: "Paper lighting balanced and drawing centered.",
      },
      {
        heading: "3. Standard 224x224 input",
        buildFrame: () => buildHowStepImageFrame(
          input224Thumb,
          `Drawing of ${sampleTitle} resized to 224 by 224 pixels`,
          "how-step-frame-grid"
        ),
        desc: "Resized into the exact 224 by 224 square the AI reads.",
      },
      {
        heading: "4. Training variation",
        buildFrame: () => buildHowStepImageFrame(
          variant0Thumb,
          `Training variation of ${sampleTitle}`
        ),
        desc: augThumbs[0]?.caption || "Gently tilted or zoomed copy used during training.",
      },
      {
        heading: "5. AI guess",
        buildFrame: () => {
          const top3 = Array.isArray(step5Pred?.top3) ? step5Pred.top3.slice(0, 3) : [];
          if (!top3.length) {
            const frame = document.createElement("div");
            frame.className = "how-step-frame how-step-frame-pred";
            const msg = document.createElement("span");
            msg.className = "how-step-placeholder muted small";
            msg.textContent = connected
              ? "Run or select a training run to see AI guesses for this exact drawing."
              : "Connect and select a run to see AI guesses.";
            frame.append(msg);
            return frame;
          }
          const frame = document.createElement("div");
          frame.className = "how-step-frame how-step-frame-pred";
          const ul = document.createElement("ul");
          ul.className = "how-pred-list";
          for (const item of top3) {
            const li = document.createElement("li");
            li.className = "conf-row";
            const lbl = document.createElement("span");
            lbl.className = "conf-label";
            lbl.textContent = planetLabel(item.label, summary);
            const bar = document.createElement("progress");
            bar.className = "conf-progress";
            bar.max = 100;
            bar.value = Math.round((item.confidence || 0) * 100);
            const pctSpan = document.createElement("span");
            pctSpan.className = "conf-pct";
            pctSpan.textContent = formatCleanPct(item.confidence);
            li.append(lbl, bar, pctSpan);
            ul.append(li);
          }
          frame.append(ul);
          return frame;
        },
        desc: "The AI scores every Solar System body and picks its highest match score.",
      },
    ];

    const strip = el("preprocessing-strip");
    if (strip) {
      strip.replaceChildren(...stepDefs.map((step) => {
        const li = document.createElement("li");
        li.className = "how-step well";

        const heading = document.createElement("h3");
        heading.className = "how-step-heading";
        heading.textContent = step.heading;

        const frame = step.buildFrame();

        const desc = document.createElement("p");
        desc.className = "how-step-desc";
        desc.textContent = step.desc;

        li.append(heading, frame, desc);
        return li;
      }));
    }

    // Practice variations section: show the chosen drawing's variations
    const augSection = el("how-aug-section");
    const augEmpty = el("aug-empty");
    const showcase = el("augmentation-showcase");
    if (!showcase) return;

    const rawVariants = augThumbs.length ? augThumbs : (primaryAug?.variants || []);
    if (!rawVariants.length) {
      if (augSection) augSection.hidden = false;
      if (augEmpty) {
        augEmpty.hidden = false;
        augEmpty.textContent = connected
          ? "No additional training variations are available for this dataset."
          : "Connect to view training variations from your dataset.";
      }
      showcase.hidden = true;
      showcase.replaceChildren();
      return;
    }

    const seenCaptions = new Set();
    const uniqueVariants = rawVariants.filter((v) => {
      const key = String(v.caption || "").trim().toLowerCase();
      if (!key || seenCaptions.has(key)) return false;
      seenCaptions.add(key);
      return true;
    });

    if (augEmpty) augEmpty.hidden = true;
    showcase.hidden = false;

    const row = document.createElement("article");
    row.className = "aug-row well";

    const heading = document.createElement("div");
    heading.className = "aug-row-title";
    heading.textContent = `${sampleTitle} · Training variations`;

    const frames = document.createElement("div");
    frames.className = "aug-frames";

    for (const variant of uniqueVariants) {
      const item = document.createElement("div");
      item.className = "aug-frame-item";
      const img = document.createElement("img");
      img.alt = `${sampleTitle}: ${variant.caption}`;
      const src = thumbSrc(variant.thumbnail);
      if (src) img.src = src;
      const cap = document.createElement("span");
      cap.className = "aug-caption";
      cap.textContent = variant.caption;
      item.append(img, cap);
      frames.append(item);
    }

    row.append(heading, frames);
    showcase.replaceChildren(row);
  }

  function drawLineChart(canvas, config) {
    if (!canvas) return;
    const { ctx, width, height } = prepareCanvas(canvas, 250);
    const bg = tokenColor("--solaria-chart-bg", "#EEF1F8");
    const gridColor = tokenColor("--solaria-chart-grid", "#B7BECE");
    const axisColor = tokenColor("--solaria-chart-axis", "#384056");
    const warmupBg = tokenColor("--solaria-chart-warmup-band", "#DCE6F2");
    const finetuneBg = tokenColor("--solaria-chart-finetune-band", "#DCECE6");

    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, width, height);

    const pad = { left: 48, right: 16, top: 18, bottom: 32 };
    const plotW = Math.max(40, width - pad.left - pad.right);
    const plotH = Math.max(40, height - pad.top - pad.bottom);

    const epochs = config.epochs || [];
    if (!epochs.length) {
      ctx.fillStyle = axisColor;
      ctx.font = "600 13px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(config.emptyText || "Waiting for epoch data...", width / 2, height / 2);
      return;
    }

    const totalX = Math.max(epochs.length, config.totalEpochs || epochs.length);
    const xForEpoch = (epNum) => {
      if (totalX <= 1) return pad.left + plotW / 2;
      return pad.left + ((epNum - 1) / (totalX - 1)) * plotW;
    };

    const warmupEpochs = Math.max(0, Math.min(totalX, config.warmupEpochs || 0));
    if (warmupEpochs > 0 && totalX > 1) {
      const splitX = xForEpoch(Math.min(totalX, warmupEpochs + 0.5));
      ctx.fillStyle = warmupBg;
      ctx.fillRect(pad.left, pad.top, Math.max(0, splitX - pad.left), plotH);
      ctx.fillStyle = finetuneBg;
      ctx.fillRect(splitX, pad.top, Math.max(0, pad.left + plotW - splitX), plotH);

      ctx.save();
      ctx.strokeStyle = gridColor;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(splitX, pad.top);
      ctx.lineTo(splitX, pad.top + plotH);
      ctx.stroke();
      ctx.restore();
    }

    const minY = config.minY;
    const maxY = config.maxY;
    const spanY = Math.max(1e-6, maxY - minY);
    const yForVal = (v) => pad.top + plotH - ((v - minY) / spanY) * plotH;

    ctx.strokeStyle = gridColor;
    ctx.lineWidth = 1;
    ctx.fillStyle = axisColor;
    ctx.font = "600 12px system-ui, sans-serif";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";

    const ticks = 4;
    for (let i = 0; i <= ticks; i++) {
      const frac = i / ticks;
      const val = minY + frac * spanY;
      const y = yForVal(val);
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(pad.left + plotW, y);
      ctx.stroke();
      const label = config.yFormat ? config.yFormat(val) : val.toFixed(2);
      ctx.fillText(label, pad.left - 6, y);
    }

    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    const xStep = Math.max(1, Math.ceil(totalX / 8));
    for (let ep = 1; ep <= totalX; ep += xStep) {
      const x = xForEpoch(ep);
      ctx.fillText(String(ep), x, pad.top + plotH + 8);
    }
    if (totalX > 1 && (totalX - 1) % xStep !== 0) {
      ctx.fillText(String(totalX), xForEpoch(totalX), pad.top + plotH + 8);
    }

    ctx.strokeStyle = axisColor;
    ctx.beginPath();
    ctx.moveTo(pad.left, pad.top);
    ctx.lineTo(pad.left, pad.top + plotH);
    ctx.lineTo(pad.left + plotW, pad.top + plotH);
    ctx.stroke();

    for (const series of config.series) {
      const pts = epochs
        .map((ep) => ({ x: xForEpoch(ep.epoch), y: yForVal(series.getValue(ep)), ep }))
        .filter((p) => Number.isFinite(p.y));
      if (!pts.length) continue;

      ctx.save();
      ctx.strokeStyle = series.color;
      ctx.lineWidth = 2.4;
      if (Array.isArray(series.dash) && typeof ctx.setLineDash === "function") {
        ctx.setLineDash(series.dash);
      }
      ctx.beginPath();
      pts.forEach((p, idx) => {
        if (idx === 0) ctx.moveTo(p.x, p.y);
        else ctx.lineTo(p.x, p.y);
      });
      ctx.stroke();
      ctx.restore();

      const marker = series.marker || "circle";
      for (const p of pts) {
        ctx.fillStyle = series.color;
        const r = p.ep.is_best && series.highlightBest ? 5 : 3.2;
        ctx.beginPath();
        if (marker === "square") {
          ctx.fillRect(p.x - r, p.y - r, r * 2, r * 2);
        } else if (marker === "triangle") {
          ctx.moveTo(p.x, p.y - r - 1);
          ctx.lineTo(p.x + r + 1, p.y + r);
          ctx.lineTo(p.x - r - 1, p.y + r);
          ctx.closePath();
          ctx.fill();
        } else {
          ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
          ctx.fill();
        }
        if (p.ep.is_best && series.highlightBest) {
          ctx.strokeStyle = bg;
          ctx.lineWidth = 1.6;
          ctx.stroke();
        }
      }
    }
  }

  function renderDeveloperCharts() {
    const run = currentRun;
    const epochs = Array.isArray(run?.epochs) ? run.epochs : [];
    const totalEpochs = run?.config?.epochs || epochs.length;
    const warmupEpochs = run?.config?.warmup_epochs || 0;

    const trainColor = tokenColor("--solaria-chart-train", "#0F5368");
    const valLossColor = tokenColor("--solaria-chart-loss-val", "#8A310F");
    const valAccColor = tokenColor("--solaria-chart-val", "#0A593B");
    const f1Color = tokenColor("--solaria-chart-f1", "#5B338C");

    const lossVals = epochs.flatMap((ep) => [ep.train_loss, ep.val_loss]).filter((v) => typeof v === "number" && Number.isFinite(v));
    const maxLoss = lossVals.length ? Math.max(0.5, Math.max(...lossVals) * 1.1) : 2.5;

    drawLineChart(el("dev-loss-canvas"), {
      epochs,
      totalEpochs,
      warmupEpochs,
      minY: 0,
      maxY: maxLoss,
      yFormat: (v) => v.toFixed(2),
      emptyText: "Loss telemetry appears after epoch 1.",
      series: [
        { color: trainColor, dash: [], marker: "circle", getValue: (ep) => ep.train_loss },
        { color: valLossColor, dash: [6, 4], marker: "square", getValue: (ep) => ep.val_loss },
      ],
    });

    drawLineChart(el("dev-acc-canvas"), {
      epochs,
      totalEpochs,
      warmupEpochs,
      minY: 0,
      maxY: 1,
      yFormat: (v) => `${Math.round(v * 100)}%`,
      emptyText: "Accuracy & F1 telemetry appears after epoch 1.",
      series: [
        { color: trainColor, dash: [6, 4], marker: "square", getValue: (ep) => ep.train_accuracy },
        { color: valAccColor, dash: [], marker: "circle", highlightBest: true, getValue: (ep) => ep.val_accuracy },
        { color: f1Color, dash: [2, 3], marker: "triangle", getValue: (ep) => ep.val_macro_f1 },
      ],
    });

    if (!epochs.length) {
      text("dev-loss-summary", "No epoch loss telemetry yet.");
      text("dev-acc-summary", "No epoch accuracy telemetry yet.");
    } else {
      const last = epochs[epochs.length - 1];
      text("dev-loss-summary", `Epoch ${last.epoch}: train loss ${formatNum(last.train_loss)}, val loss ${formatNum(last.val_loss)}.`);
      text("dev-acc-summary", `Epoch ${last.epoch}: train acc ${formatPct(last.train_accuracy)}, val acc ${formatPct(last.val_accuracy)}, macro F1 ${formatPct(last.val_macro_f1)}.`);
    }
  }

  function renderConfusionMatrix(evalData, summary) {
    const table = el("confusion-matrix-table");
    const inspector = el("cm-inspector");
    if (!table) return;
    const matrix = evalData?.confusion_matrix;
    const classes = evalData?.classes;

    if (!Array.isArray(matrix) || !matrix.length || !Array.isArray(classes) || !classes.length) {
      text("cm-inspector", "Select or hover a matrix cell to inspect true vs predicted counts.");
      const tbody = document.createElement("tbody");
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.className = "empty-cell";
      td.textContent = "Confusion matrix appears once validation metrics are available.";
      tr.append(td);
      tbody.append(tr);
      table.replaceChildren(tbody);
      return;
    }

    const rowTotals = matrix.map((row) => row.reduce((a, b) => a + Number(b || 0), 0));
    const thead = document.createElement("thead");
    const headRow = document.createElement("tr");
    const corner = document.createElement("th");
    corner.textContent = "True \\ Pred";
    headRow.append(corner);
    for (const cls of classes) {
      const th = document.createElement("th");
      const name = planetLabel(cls, summary);
      th.textContent = (cls === "sun" || cls === "the_sun" || name === "The Sun") ? "Sun" : name.slice(0, 4);
      th.title = name;
      headRow.append(th);
    }
    thead.append(headRow);

    const tbody = document.createElement("tbody");
    const inspectCell = (rIdx, cIdx, count, cellEl) => {
      for (const active of table.querySelectorAll(".cm-cell.is-selected")) {
        active.classList.remove("is-selected");
      }
      cellEl.classList.add("is-selected");
      const trueName = planetLabel(classes[rIdx], summary);
      const predName = planetLabel(classes[cIdx], summary);
      const rowTotal = rowTotals[rIdx] || 0;
      const pct = rowTotal > 0 ? ` (${((count / rowTotal) * 100).toFixed(1)}% of ${trueName} row)` : "";
      if (inspector) {
        inspector.textContent = `True ${trueName} predicted as ${predName}: ${count} ${count === 1 ? "sample" : "samples"}${pct}`;
      }
    };

    matrix.forEach((row, rIdx) => {
      const tr = document.createElement("tr");
      const rowHead = document.createElement("th");
      rowHead.className = "cm-row-head";
      rowHead.textContent = planetLabel(classes[rIdx], summary);
      tr.append(rowHead);

      const rowMax = Math.max(1, rowTotals[rIdx] || 1);
      row.forEach((rawCount, cIdx) => {
        const count = Number(rawCount || 0);
        const td = document.createElement("td");
        let level = 0;
        if (count > 0) {
          const ratio = count / rowMax;
          if (ratio >= 0.8) level = 5;
          else if (ratio >= 0.6) level = 4;
          else if (ratio >= 0.4) level = 3;
          else if (ratio >= 0.2) level = 2;
          else level = 1;
        }
        const cue = rIdx === cIdx ? " cm-diag" : (count > 0 ? " cm-off" : "");
        td.className = `cm-cell cm-${level}${cue}`;
        td.tabIndex = 0;
        td.textContent = String(count);
        td.setAttribute("aria-label", `True ${planetLabel(classes[rIdx], summary)} predicted as ${planetLabel(classes[cIdx], summary)}: ${count}`);
        td.addEventListener("mouseenter", () => inspectCell(rIdx, cIdx, count, td));
        td.addEventListener("focus", () => inspectCell(rIdx, cIdx, count, td));
        td.addEventListener("click", () => inspectCell(rIdx, cIdx, count, td));
        tr.append(td);
      });
      tbody.append(tr);
    });

    table.replaceChildren(thead, tbody);
  }

  function renderDeveloperTablesAndDetails() {
    const run = currentRun;
    const summary = getSummary(run);
    const evalData = run?.best_evaluation || run?.latest_evaluation || null;

    renderConfusionMatrix(evalData, summary);

    const covBody = el("coverage-tbody");
    const covRows = Array.isArray(evalData?.coverage_vs_accuracy) ? evalData.coverage_vs_accuracy : [];
    if (covBody) {
      if (!covRows.length) {
        const tr = document.createElement("tr");
        const td = document.createElement("td");
        td.colSpan = 3;
        td.className = "empty-cell";
        td.textContent = "No evaluation data yet.";
        tr.append(td);
        covBody.replaceChildren(tr);
      } else {
        covBody.replaceChildren(...covRows.map((row) => {
          const tr = document.createElement("tr");
          const c1 = document.createElement("td");
          c1.textContent = formatPct(row.threshold, 0);
          const c2 = document.createElement("td");
          c2.className = "num";
          c2.textContent = (typeof row.accepted_count === "number" && typeof row.total_count === "number")
            ? `${row.accepted_count} of ${row.total_count} (${formatPct(row.accepted_fraction, 0)})`
            : formatPct(row.accepted_fraction, 1);
          const c3 = document.createElement("td");
          c3.className = "num";
          c3.textContent = row.accepted_accuracy == null ? "N/A" : formatPct(row.accepted_accuracy, 1);
          tr.append(c1, c2, c3);
          return tr;
        }));
      }
    }

    const pcBody = el("per-class-tbody");
    const pcRows = Array.isArray(evalData?.per_class) ? evalData.per_class : [];
    if (pcBody) {
      if (!pcRows.length) {
        const tr = document.createElement("tr");
        const td = document.createElement("td");
        td.colSpan = 5;
        td.className = "empty-cell";
        td.textContent = "Per-class metrics appear once validation metrics are available.";
        tr.append(td);
        pcBody.replaceChildren(tr);
      } else {
        pcBody.replaceChildren(...pcRows.map((row) => {
          const tr = document.createElement("tr");
          const cells = [
            { text: row.display_name || planetLabel(row.label, summary), num: false },
            { text: String(row.support ?? 0), num: true },
            { text: formatPct(row.precision), num: true },
            { text: formatPct(row.recall), num: true },
            { text: formatPct(row.f1), num: true },
          ];
          for (const c of cells) {
            const td = document.createElement("td");
            if (c.num) td.className = "num";
            td.textContent = c.text;
            tr.append(td);
          }
          return tr;
        }));
      }
    }

    const mistakes = Array.isArray(evalData?.misclassified_samples) ? evalData.misclassified_samples : [];
    const totalMistakes = typeof evalData?.total_misclassified === "number"
      ? evalData.total_misclassified
      : mistakes.length;
    text(
      "misclassified-count",
      totalMistakes > mistakes.length
        ? `${totalMistakes} mistakes (showing ${mistakes.length})`
        : `${totalMistakes} ${totalMistakes === 1 ? "mistake" : "mistakes"}`
    );
    const misGrid = el("misclassified-grid");
    const misEmpty = el("misclassified-empty");
    if (misGrid && misEmpty) {
      if (!mistakes.length) {
        misEmpty.hidden = false;
        misGrid.hidden = true;
        misGrid.replaceChildren();
      } else {
        misEmpty.hidden = true;
        misGrid.hidden = false;
        misGrid.replaceChildren(...mistakes.slice(0, 12).map((item) => {
          const card = document.createElement("article");
          card.className = "misclassified-card";

          const frame = document.createElement("div");
          frame.className = "sample-thumb-frame";
          const img = document.createElement("img");
          img.alt = `Misclassified ${planetLabel(item.true_label, summary)}`;
          const src = thumbSrc(item.thumbnail);
          if (src) img.src = src;
          frame.append(img);

          const info = document.createElement("div");
          info.className = "misclassified-info";
          const trueLine = document.createElement("strong");
          trueLine.textContent = `True: ${planetLabel(item.true_label, summary)}`;
          const predLine = document.createElement("span");
          predLine.textContent = `Predicted: ${planetLabel(item.predicted_label, summary)} (${formatPct(item.confidence)})`;
          info.append(trueLine, predLine);

          if (Array.isArray(item.top3) && item.top3.length) {
            const ul = document.createElement("ul");
            ul.className = "misclassified-top3";
            for (const t of item.top3.slice(0, 3)) {
              const li = document.createElement("li");
              li.textContent = `${planetLabel(t.label, summary)}: ${formatPct(t.confidence, 0)}`;
              ul.append(li);
            }
            info.append(ul);
          }
          card.append(frame, info);
          return card;
        }));
      }
    }

    const env = run?.environment || {};
    const cfg = run?.config || {};
    text("dev-env-device", env.device || (run?.mode === "demo" ? "demo" : "—"));
    text("dev-env-backbone", cfg.backbone || "—");
    text("dev-env-source", env.dataset_source || datasetInfo?.dataset_source || "—");
    text("dev-env-duration", formatDuration(run?.duration_seconds));

    text("dev-hp-epochs", cfg.epochs != null ? String(cfg.epochs) : "—");
    text("dev-hp-warmup", cfg.warmup_epochs != null ? String(cfg.warmup_epochs) : "—");
    text("dev-hp-batch", cfg.batch_size != null ? String(cfg.batch_size) : "—");
    text("dev-hp-lr", cfg.learning_rate != null ? String(cfg.learning_rate) : "—");
    text("dev-hp-ftlr", cfg.fine_tune_learning_rate != null ? String(cfg.fine_tune_learning_rate) : "—");
    text("dev-hp-seed", cfg.seed != null ? String(cfg.seed) : "—");
    text("dev-hp-imgsize", cfg.image_size != null ? `${cfg.image_size} px` : "—");
    text("dev-hp-gray", cfg.grayscale != null ? (cfg.grayscale ? "Yes" : "No") : "—");
    text("dev-hp-pretrained", cfg.pretrained != null ? (cfg.pretrained ? "Yes (ImageNet)" : "No (scratch)") : "—");

    const warnings = Array.isArray(env.dataset_warnings) && env.dataset_warnings.length
      ? env.dataset_warnings
      : (Array.isArray(datasetInfo?.dataset_summary?.warnings) ? datasetInfo.dataset_summary.warnings : []);
    const warnList = el("dev-warnings-list");
    if (warnList) {
      if (!warnings.length) {
        const li = document.createElement("li");
        li.textContent = "No dataset warnings.";
        warnList.replaceChildren(li);
      } else {
        warnList.replaceChildren(...warnings.map((w) => {
          const li = document.createElement("li");
          li.textContent = String(w);
          return li;
        }));
      }
    }
  }

  function renderAll() {
    updateControls();
    renderRunSelector();
    renderVerdictCard();
    renderStage();
    renderEpochGrid();
    renderClassroomAccuracyChart();
    renderDatasetBalance();
    renderPreprocessingAndAugmentations();
    renderDeveloperCharts();
    renderDeveloperTablesAndDetails();
  }

  function scheduleChartRedraw() {
    if (activeTab !== "training" || (typeof document !== "undefined" && document.hidden)) return;
    requestAnimationFrame(() => {
      if (activeTab !== "training" || (typeof document !== "undefined" && document.hidden)) return;
      if (audience === "developer") {
        renderDeveloperCharts();
        renderDeveloperDatasetCanvas();
      }
    });
  }

  function setAudience(mode) {
    audience = mode === "developer" ? "developer" : "classroom";
    const isDev = audience === "developer";
    const classroomBtn = el("view-classroom");
    const devBtn = el("view-developer");
    const classroomPanel = el("panel-classroom");
    const devPanel = el("panel-developer");
    if (classroomBtn) classroomBtn.setAttribute("aria-pressed", String(!isDev));
    if (devBtn) devBtn.setAttribute("aria-pressed", String(isDev));
    if (classroomPanel) classroomPanel.hidden = isDev;
    if (devPanel) devPanel.hidden = !isDev;
    scheduleChartRedraw();
  }

  async function fetchRunDetail(runId, capturedGen) {
    if (!runId || !bridge || !connected) return;
    const payload = await bridge.request(`/v1/training/runs/${encodeURIComponent(runId)}`);
    if (!connected || capturedGen !== sessionGen) return;
    if (payload && payload.run) {
      currentRun = payload.run;
      selectedRunId = payload.run.run_id;
    }
  }

  async function loadInitial(capturedGen) {
    if (!bridge || !connected) return;
    const [dsRes, runsRes, statusRes] = await Promise.allSettled([
      bridge.request("/v1/training/dataset"),
      bridge.request("/v1/training/runs"),
      bridge.request("/v1/training/status"),
    ]);
    if (!connected || capturedGen !== sessionGen) return;

    let anySuccess = false;
    let firstError = "";

    if (dsRes.status === "fulfilled") {
      anySuccess = true;
      datasetInfo = dsRes.value;
      applyDatasetDefaults();
    } else if (dsRes.reason) {
      firstError = dsRes.reason.message || "Could not load training dataset.";
    }

    if (runsRes.status === "fulfilled") {
      anySuccess = true;
      runsList = Array.isArray(runsRes.value.runs) ? runsRes.value.runs : [];
      const activeId = runsRes.value.active_run_id;
      if (activeId) {
        selectedRunId = activeId;
        followLive = true;
        const followCb = el("scrubber-follow");
        if (followCb) followCb.checked = true;
      } else if (!selectedRunId || !runsList.some((r) => r.run_id === selectedRunId)) {
        selectedRunId = runsList.length ? runsList[0].run_id : "";
        if (!selectedRunId) currentRun = null;
      }
    } else if (!firstError && runsRes.reason) {
      firstError = runsRes.reason.message || "Could not load training runs.";
    }

    if (statusRes.status === "fulfilled") {
      anySuccess = true;
      statusInfo = statusRes.value;
      if (statusInfo.run_id && statusInfo.state === "running") {
        selectedRunId = statusInfo.run_id;
      }
    } else if (!firstError && statusRes.reason) {
      firstError = statusRes.reason.message || "Could not load training status.";
    }

    lastApiError = anySuccess ? "" : (firstError || "Could not reach training endpoints.");

    if (selectedRunId) {
      try {
        await fetchRunDetail(selectedRunId, capturedGen);
        if (currentRun?.epochs?.length) {
          scrubEpoch = currentRun.epochs.length;
        }
      } catch (_err) {
        // Keep partial dataset/status view if single run fetch fails
      }
    }
    if (statusInfo && statusInfo.state === "running") {
      setSettingsOpen(false);
    }
    renderAll();
    schedulePoll();
  }

  async function pollTick(capturedGen) {
    if (!bridge || !connected || capturedGen !== sessionGen) return;
    try {
      const nextStatus = await bridge.request("/v1/training/status");
      if (!connected || capturedGen !== sessionGen) return;
      lastApiError = "";
      const prevState = statusInfo ? statusInfo.state : null;
      const prevEpoch = statusInfo ? statusInfo.epoch : null;
      const prevRunId = statusInfo ? statusInfo.run_id : null;
      statusInfo = nextStatus;

      const transitioned = prevState !== nextStatus.state || prevRunId !== nextStatus.run_id;
      const newEpoch = nextStatus.epoch !== prevEpoch;

      if (nextStatus.state === "running" && nextStatus.run_id && followLive) {
        selectedRunId = nextStatus.run_id;
      }

      if (transitioned || (activeTab === "training" && (newEpoch || nextStatus.state === "running"))) {
        try {
          const runsRes = await bridge.request("/v1/training/runs");
          if (connected && capturedGen === sessionGen) {
            runsList = Array.isArray(runsRes.runs) ? runsRes.runs : [];
            if (!selectedRunId && nextStatus.run_id) selectedRunId = nextStatus.run_id;
          }
        } catch (_err) {
          // Ignore transient runs-list poll error
        }
        if (selectedRunId && (activeTab === "training" || transitioned)) {
          try {
            await fetchRunDetail(selectedRunId, capturedGen);
          } catch (_err) {
            // Ignore transient detail poll error
          }
        }
      }
      if (connected && capturedGen === sessionGen) {
        if (activeTab === "training" || transitioned) renderAll();
        else renderVerdictCard();
      }
    } catch (_err) {
      // Background polling avoids noisy notice overrides; 401 is handled by bridge.request
    } finally {
      if (connected && capturedGen === sessionGen) schedulePoll();
    }
  }

  // Event wiring
  const viewClassroomBtn = el("view-classroom");
  if (viewClassroomBtn) viewClassroomBtn.addEventListener("click", () => setAudience("classroom"));
  const viewDeveloperBtn = el("view-developer");
  if (viewDeveloperBtn) viewDeveloperBtn.addEventListener("click", () => setAudience("developer"));

  const btnNewRun = el("btn-new-run");
  if (btnNewRun) {
    btnNewRun.addEventListener("click", () => {
      if (!connected) {
        if (window.SolariaDashboard && typeof window.SolariaDashboard.openConnectionPopover === "function") {
          window.SolariaDashboard.openConnectionPopover();
        }
        return;
      }
      setSettingsOpen(true);
      const modeInput = el("train-mode");
      if (modeInput && !modeInput.disabled) {
        modeInput.focus();
      } else {
        const closeBtn = el("btn-close-settings");
        if (closeBtn) closeBtn.focus();
      }
    });
  }

  const btnToggleSettings = el("btn-toggle-settings");
  if (btnToggleSettings) {
    btnToggleSettings.addEventListener("click", () => {
      if (!connected) return;
      const nextOpen = !settingsOpen;
      setSettingsOpen(nextOpen);
      if (nextOpen) {
        const modeInput = el("train-mode");
        const runSelect = el("train-run-select");
        const closeBtn = el("btn-close-settings");
        if (modeInput && !modeInput.disabled) modeInput.focus();
        else if (runSelect && !runSelect.disabled) runSelect.focus();
        else if (closeBtn) closeBtn.focus();
      }
    });
  }

  const btnCloseSettings = el("btn-close-settings");
  if (btnCloseSettings) {
    btnCloseSettings.addEventListener("click", () => {
      setSettingsOpen(false);
      const toggleBtn = el("btn-toggle-settings");
      if (toggleBtn && !toggleBtn.disabled) toggleBtn.focus();
    });
  }

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && settingsOpen) {
      event.preventDefault();
      setSettingsOpen(false);
      const toggleBtn = el("btn-toggle-settings");
      if (toggleBtn && !toggleBtn.disabled) toggleBtn.focus();
    }
  });

  const refreshBtn = el("train-refresh");
  if (refreshBtn) {
    refreshBtn.addEventListener("click", async () => {
      if (!connected || !bridge) return;
      const capturedGen = sessionGen;
      try {
        await loadInitial(capturedGen);
      } catch (error) {
        lastApiError = error.message || "Failed to refresh training state.";
        renderVerdictCard();
        bridge.notify(lastApiError, "error");
      }
    });
  }

  const runSelectEl = el("train-run-select");
  if (runSelectEl) {
    runSelectEl.addEventListener("change", async () => {
      const nextId = runSelectEl.value;
      if (!nextId || !connected || !bridge) return;
      selectedRunId = nextId;
      lastApiError = "";
      const isLive = Boolean(statusInfo && statusInfo.state === "running" && statusInfo.run_id === nextId);
      followLive = isLive;
      const followCb = el("scrubber-follow");
      if (followCb) followCb.checked = isLive;
      stopPlayback();
      const capturedGen = sessionGen;
      try {
        await fetchRunDetail(nextId, capturedGen);
        scrubEpoch = currentRun?.epochs?.length || 1;
        selectedSampleId = "";
        renderAll();
      } catch (error) {
        bridge.notify(error.message || "Could not load selected training run.", "error");
      }
    });
  }

  const modeSelectControl = el("train-mode");
  if (modeSelectControl) {
    modeSelectControl.addEventListener("change", () => {
      updateControls();
    });
  }

  const backboneControl = el("train-backbone");
  if (backboneControl) {
    backboneControl.addEventListener("change", updateControls);
  }
  const pretrainedControl = el("train-pretrained");
  if (pretrainedControl) {
    pretrainedControl.addEventListener("change", updateControls);
  }

  const epochsControl = el("train-epochs");
  if (epochsControl) {
    epochsControl.addEventListener("input", () => {
      syncEpochPresetButtons(epochsControl.value);
    });
  }
  for (const preset of EPOCH_PRESETS) {
    const presetBtn = el(`preset-epochs-${preset}`);
    if (presetBtn) {
      presetBtn.addEventListener("click", () => {
        if (epochsControl) epochsControl.value = String(preset);
        syncEpochPresetButtons(preset);
      });
    }
  }

  const howBodySelect = el("how-body-select");
  if (howBodySelect) {
    howBodySelect.addEventListener("change", () => {
      selectedHowSampleId = howBodySelect.value;
      renderPreprocessingAndAugmentations();
    });
  }

  const startForm = el("train-start-form");
  if (startForm) {
    startForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!connected || !bridge || startingOrStopping) return;
      const epochs = Math.max(1, Math.min(100, parseInt(el("train-epochs").value, 10) || 20));
      const warmup = Math.max(0, Math.min(epochs, parseInt(el("train-warmup").value, 10) || 0));
      const batchSize = Math.max(2, Math.min(64, parseInt(el("train-batch-size").value, 10) || 8));
      const seed = parseInt(el("train-seed").value, 10);
      const pretrainedCb = el("train-pretrained");
      const earlyCb = el("train-early-stopping");
      const earlyPatience = Math.max(1, Math.min(50, parseInt(el("train-early-patience")?.value, 10) || 6));
      const payload = {
        mode: el("train-mode").value === "real" ? "real" : "demo",
        epochs,
        warmup_epochs: warmup,
        batch_size: batchSize,
        backbone: el("train-backbone").value || "mobilenet_v3_small",
        seed: Number.isFinite(seed) ? seed : 42,
        pretrained: pretrainedCb ? Boolean(pretrainedCb.checked) : true,
        early_stopping: earlyCb ? Boolean(earlyCb.checked) : true,
        early_stopping_patience: earlyPatience,
      };

      startingOrStopping = true;
      updateControls();
      const capturedGen = sessionGen;
      try {
        const result = await bridge.request("/v1/training/start", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (!connected || capturedGen !== sessionGen) return;
        lastApiError = "";
        if (result.status) statusInfo = result.status;
        if (result.run) {
          currentRun = result.run;
          selectedRunId = result.run.run_id;
          selectedSampleId = "";
        }
        followLive = true;
        const followCb = el("scrubber-follow");
        if (followCb) followCb.checked = true;
        stopPlayback();
        setSettingsOpen(false);
        const runsRes = await bridge.request("/v1/training/runs");
        if (connected && capturedGen === sessionGen) {
          runsList = Array.isArray(runsRes.runs) ? runsRes.runs : [];
          renderAll();
          schedulePoll();
          bridge.notify(`Started ${payload.mode === "real" ? "Real PyTorch" : "Classroom Demo"} training.`, "success");
        }
      } catch (error) {
        lastApiError = error.message || "Could not start training.";
        renderVerdictCard();
        bridge.notify(lastApiError, "error");
      } finally {
        startingOrStopping = false;
        updateControls();
      }
    });
  }

  const stopBtn = el("train-stop-btn");
  if (stopBtn) {
    stopBtn.addEventListener("click", async () => {
      if (!connected || !bridge || startingOrStopping) return;
      startingOrStopping = true;
      updateControls();
      const capturedGen = sessionGen;
      try {
        const result = await bridge.request("/v1/training/cancel", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: "{}",
        });
        if (!connected || capturedGen !== sessionGen) return;
        lastApiError = "";
        if (result.status) statusInfo = result.status;
        if (selectedRunId) await fetchRunDetail(selectedRunId, capturedGen);
        renderAll();
        schedulePoll();
        bridge.notify("Training stop requested.", "warning");
      } catch (error) {
        lastApiError = error.message || "Could not stop training.";
        renderVerdictCard();
        bridge.notify(lastApiError, "error");
      } finally {
        startingOrStopping = false;
        updateControls();
      }
    });
  }

  const scrubberEl = el("epoch-scrubber");
  if (scrubberEl) {
    scrubberEl.addEventListener("input", () => {
      stopPlayback();
      followLive = false;
      const followCb = el("scrubber-follow");
      if (followCb) followCb.checked = false;
      scrubEpoch = parseInt(scrubberEl.value, 10) || 1;
      renderStage();
      renderEpochGrid();
      renderClassroomAccuracyChart();
    });
  }

  const followEl = el("scrubber-follow");
  if (followEl) {
    followEl.addEventListener("change", () => {
      followLive = followEl.checked;
      if (followLive) {
        stopPlayback();
        renderStage();
        renderEpochGrid();
        renderClassroomAccuracyChart();
      }
    });
  }

  const playEl = el("scrubber-play");
  if (playEl) {
    playEl.addEventListener("click", () => {
      const epochs = currentRun?.epochs || [];
      if (epochs.length < 2) return;
      if (playTimer) {
        stopPlayback();
        return;
      }
      followLive = false;
      const followCb = el("scrubber-follow");
      if (followCb) followCb.checked = false;

      if (prefersReducedMotion()) {
        scrubEpoch = scrubEpoch >= epochs.length ? 1 : scrubEpoch + 1;
        renderStage();
        renderEpochGrid();
        renderClassroomAccuracyChart();
        return;
      }

      if (scrubEpoch >= epochs.length) scrubEpoch = 1;
      renderStage();
      renderEpochGrid();
      renderClassroomAccuracyChart();
      playTimer = setInterval(() => {
        const total = currentRun?.epochs?.length || 0;
        if ((typeof document !== "undefined" && document.hidden) || activeTab !== "training" || total < 2 || prefersReducedMotion()) {
          stopPlayback();
          return;
        }
        scrubEpoch = scrubEpoch >= total ? 1 : scrubEpoch + 1;
        renderStage();
        renderEpochGrid();
        renderClassroomAccuracyChart();
      }, 750);
      updatePlayButtonLabel();
    });
  }

  document.addEventListener("visibilitychange", () => {
    if (typeof document !== "undefined" && document.hidden) {
      stopPolling();
      stopPlayback();
      return;
    }
    if (!connected) return;
    if (activeTab === "training") {
      scheduleChartRedraw();
      if (!datasetInfo) loadInitial(sessionGen);
      else pollTick(sessionGen);
    } else if (activeTab === "how") {
      if (!datasetInfo) loadInitial(sessionGen);
      else schedulePoll();
    } else if (statusInfo && statusInfo.state === "running") {
      pollTick(sessionGen);
    }
  });

  window.addEventListener("resize", scheduleChartRedraw);

  window.SolariaTraining = {
    canExportSelectedRun() {
      return Boolean(connected && bridge && currentRun && currentRun.mode === "real" && currentRun.state === "completed");
    },
    async exportSelectedRun() {
      if (!connected || !bridge || !currentRun || currentRun.mode !== "real" || currentRun.state !== "completed") {
        return null;
      }
      try {
        const res = await bridge.request(`/v1/training/runs/${encodeURIComponent(currentRun.run_id)}/export`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: "{}",
        });
        if (window.SolariaDashboard && typeof window.SolariaDashboard.showExportResult === "function") {
          window.SolariaDashboard.showExportResult(res);
        }
        if (window.SolariaDashboard && typeof window.SolariaDashboard.refreshHealth === "function") {
          await window.SolariaDashboard.refreshHealth();
        }
        bridge.notify("Exported classroom model. Restart SolariaAI before class to load it.", "success");
        return res;
      } catch (error) {
        bridge.notify(error.message || "Could not export selected run.", "error");
        return null;
      }
    },
    onConnect(nextBridge) {
      sessionGen++;
      stopPolling();
      stopPlayback();
      bridge = nextBridge;
      connected = true;
      defaultsApplied = false;
      datasetInfo = null;
      runsList = [];
      statusInfo = null;
      selectedRunId = "";
      currentRun = null;
      lastApiError = "";
      selectedSampleId = "";
      selectedHowSampleId = "";
      scrubEpoch = 1;
      followLive = true;
      setSettingsOpen(false);
      const followCb = el("scrubber-follow");
      if (followCb) followCb.checked = true;
      renderAll();
      loadInitial(sessionGen);
    },
    onDisconnect() {
      sessionGen++;
      stopPolling();
      stopPlayback();
      connected = false;
      bridge = null;
      defaultsApplied = false;
      datasetInfo = null;
      runsList = [];
      statusInfo = null;
      selectedRunId = "";
      currentRun = null;
      lastApiError = "";
      selectedSampleId = "";
      selectedHowSampleId = "";
      scrubEpoch = 1;
      followLive = true;
      setSettingsOpen(false);
      const followCb = el("scrubber-follow");
      if (followCb) followCb.checked = true;
      renderAll();
    },
    onTabChange(tabName) {
      if (tabName === "training" || tabName === "how" || tabName === "readiness") {
        activeTab = tabName;
      } else {
        activeTab = "scans";
      }
      if (activeTab !== "training") {
        stopPlayback();
      }
      if (typeof document !== "undefined" && document.hidden) {
        stopPolling();
        return;
      }
      if (activeTab === "training") {
        scheduleChartRedraw();
        if (connected) {
          if (!datasetInfo) loadInitial(sessionGen);
          else pollTick(sessionGen);
        }
      } else if (activeTab === "how" || activeTab === "readiness") {
        if (connected && !datasetInfo) {
          loadInitial(sessionGen);
        } else {
          renderPreprocessingAndAugmentations();
          updateControls();
          schedulePoll();
        }
      } else {
        schedulePoll();
      }
    },
  };

  renderAll();
})();
