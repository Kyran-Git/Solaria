"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const text = (id, value) => { el(id).textContent = value; };

  const DISPLAY_NAMES = {
    earth: "Earth",
    moon: "Moon",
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

  const DEFAULT_STEPS = [
    { title: "Crop to ink", description: "Trim blank page margins around the drawing." },
    { title: "Center on square", description: "Pad to a clean 1:1 canvas without stretching." },
    { title: "Resize to 224 px", description: "Scale uniformly for the neural network input." },
    { title: "Practice copies", description: "Rotate and zoom slightly during training only." },
    { title: "Score 10 planets", description: "Output confidence percentages across all 10 bodies." },
  ];

  // Starting validation accuracy threshold for marking a saved checkpoint ready; guess for the team to tune.
  const READY_ACCURACY_THRESHOLD = 0.5;
  const CHANCE_TOLERANCE = 0.01;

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

  let scrubEpoch = 1;
  let followLive = true;
  let playTimer = null;
  let pollTimer = null;
  let startingOrStopping = false;
  let notImprovingBanner = null;

  function plannedTotalEpochs(run) {
    return run?.config?.epochs ?? statusInfo?.total_epochs ?? 0;
  }

  function bestEpochForRun(run) {
    if (!run?.epochs?.length) return null;
    return (run.best_epoch != null && run.epochs.find((ep) => ep.epoch === run.best_epoch))
      || run.epochs.reduce((best, ep) => (ep.val_accuracy >= best.val_accuracy ? ep : best), run.epochs[0]);
  }

  function isStuckAtChance(run) {
    const epochs = Array.isArray(run?.epochs) ? run.epochs : [];
    if (epochs.length < 3) return false;
    const summary = run?.dataset_summary || datasetInfo?.dataset_summary;
    const numClasses = (Array.isArray(summary?.classes) && summary.classes.length)
      || (Array.isArray(summary?.per_class) && summary.per_class.length)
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

  function tokenColor(name, fallback) {
    const val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return val || fallback;
  }

  function thumbSrc(thumb) {
    if (!thumb || !thumb.base64) return "";
    const mime = thumb.content_type || "image/png";
    return `data:${mime};base64,${thumb.base64}`;
  }

  function stopPlayback() {
    if (playTimer) {
      clearInterval(playTimer);
      playTimer = null;
    }
    text("scrubber-play", "Play");
  }

  function stopPolling() {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function schedulePoll() {
    stopPolling();
    if (!connected) return;
    const isRunning = statusInfo && statusInfo.state === "running";
    const intervalMs = isRunning ? 1500 : 6000;
    const capturedGen = sessionGen;
    pollTimer = setTimeout(() => {
      if (!connected || capturedGen !== sessionGen) return;
      pollTick(capturedGen);
    }, intervalMs);
  }

  function updateHeaderBadges() {
    if (!bridge || typeof bridge.setTrainingBadge !== "function") return;
    if (!connected || !statusInfo || !statusInfo.state || statusInfo.state === "idle") {
      bridge.setTrainingBadge(null);
      return;
    }
    const st = statusInfo.state;
    const ep = Number(statusInfo.epoch || 0);
    const total = Number(statusInfo.total_epochs || 0);
    const accText = typeof statusInfo.val_accuracy === "number" ? ` · ${formatPct(statusInfo.val_accuracy, 0)}` : "";
    if (st === "running") {
      bridge.setTrainingBadge({
        visible: true,
        tone: "running",
        text: total > 0 ? `Training ${ep}/${total}${accText}` : "Training AI",
        tabText: total > 0 ? `${ep}/${total}` : "Live",
      });
    } else if (st === "completed") {
      const matchingRun = currentRun && currentRun.run_id === statusInfo.run_id ? currentRun : null;
      const bestEp = bestEpochForRun(matchingRun);
      const listItem = runsList.find((r) => r.run_id === statusInfo.run_id);
      const readyAcc = bestEp
        ? bestEp.val_accuracy
        : (typeof listItem?.best_val_accuracy === "number" ? listItem.best_val_accuracy : statusInfo.val_accuracy);
      const readyAccText = typeof readyAcc === "number" ? ` · ${formatPct(readyAcc, 0)}` : accText;
      const hasReadyAcc = typeof readyAcc === "number" && readyAcc >= READY_ACCURACY_THRESHOLD;
      if (statusInfo.model_ready && !hasReadyAcc) {
        bridge.setTrainingBadge({
          visible: true,
          tone: "warn",
          text: `Not accurate enough yet${readyAccText}`,
          tabText: "Low acc",
        });
      } else {
        bridge.setTrainingBadge({
          visible: true,
          tone: "ok",
          text: statusInfo.model_ready ? `Checkpoint saved${readyAccText}` : `Run complete${readyAccText}`,
          tabText: statusInfo.model_ready ? "Saved" : "Done",
        });
      }
    } else if (st === "failed") {
      bridge.setTrainingBadge({
        visible: true,
        tone: "err",
        text: "Training failed",
        tabText: "Failed",
      });
    } else if (st === "cancelled") {
      bridge.setTrainingBadge({
        visible: true,
        tone: "warn",
        text: "Training stopped",
        tabText: "Stopped",
      });
    } else {
      bridge.setTrainingBadge(null);
    }
  }

  function updateControls() {
    const isRunning = Boolean(statusInfo && statusInfo.state === "running");
    const hasRuns = runsList.length > 0;
    const torchOk = Boolean(datasetInfo && datasetInfo.torch_available);

    el("train-run-select").disabled = !connected || !hasRuns;
    el("train-refresh").disabled = !connected;
    el("train-mode").disabled = !connected || isRunning || startingOrStopping;
    el("train-epochs").disabled = !connected || isRunning || startingOrStopping;
    el("train-backbone").disabled = !connected || isRunning || startingOrStopping;
    el("train-warmup").disabled = !connected || isRunning || startingOrStopping;
    el("train-batch-size").disabled = !connected || isRunning || startingOrStopping;
    el("train-seed").disabled = !connected || isRunning || startingOrStopping;
    el("train-start-btn").disabled = !connected || isRunning || startingOrStopping;
    el("train-stop-btn").disabled = !connected || !isRunning || startingOrStopping;

    const realOption = Array.from(el("train-mode").options).find((opt) => opt.value === "real");
    if (realOption) {
      realOption.disabled = connected && datasetInfo ? !(torchOk && datasetInfo.available) : false;
      if (realOption.disabled && el("train-mode").value === "real") {
        el("train-mode").value = "demo";
      }
    }

    if (!connected) {
      text("train-mode-note", "Connect to inspect dataset availability and PyTorch support.");
    } else if (!datasetInfo) {
      text("train-mode-note", "Loading dataset capabilities...");
    } else if (!torchOk) {
      text(
        "train-mode-note",
        `Classroom Demo is ready (${datasetInfo.dataset_source || "dataset"}). Real PyTorch is disabled because PyTorch is not installed on this runtime.`
      );
    } else if (!datasetInfo.available) {
      text(
        "train-mode-note",
        "No local drawing folders found on disk. Classroom Demo can still run using deterministic generated planet sketches."
      );
    } else {
      text(
        "train-mode-note",
        `Dataset source: ${datasetInfo.dataset_source}. Both Classroom Demo and Real PyTorch are available.`
      );
    }
  }

  function applyDatasetDefaults() {
    if (!datasetInfo || defaultsApplied) return;
    const backbones = Array.isArray(datasetInfo.supported_backbones) && datasetInfo.supported_backbones.length
      ? datasetInfo.supported_backbones
      : ["mobilenet_v3_small", "mobilenet_v3_large", "resnet18", "efficientnet_b0"];
    const bbSelect = el("train-backbone");
    bbSelect.replaceChildren(...backbones.map((name) => {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name;
      return opt;
    }));
    const defs = datasetInfo.defaults || {};
    if (defs.backbone && backbones.includes(defs.backbone)) bbSelect.value = defs.backbone;
    if (typeof defs.epochs === "number") el("train-epochs").value = String(defs.epochs);
    if (typeof defs.warmup_epochs === "number") el("train-warmup").value = String(defs.warmup_epochs);
    if (typeof defs.batch_size === "number") el("train-batch-size").value = String(defs.batch_size);
    if (typeof defs.seed === "number") el("train-seed").value = String(defs.seed);
    defaultsApplied = true;
  }

  function renderRunSelector() {
    const select = el("train-run-select");
    if (!runsList.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = connected ? "No training runs yet" : "No runs yet";
      select.replaceChildren(opt);
      select.value = "";
      return;
    }
    select.replaceChildren(...runsList.map((item) => {
      const opt = document.createElement("option");
      opt.value = item.run_id;
      const modeLabel = item.mode === "real" ? "PyTorch" : "Demo";
      const acc = typeof item.best_val_accuracy === "number" ? ` · ${formatPct(item.best_val_accuracy, 0)}` : "";
      const livePrefix = statusInfo && statusInfo.run_id === item.run_id && statusInfo.state === "running" ? "[LIVE] " : "";
      opt.textContent = `${livePrefix}${item.run_id} (${modeLabel} · ${item.state}${acc})`;
      return opt;
    }));
    if (selectedRunId && runsList.some((r) => r.run_id === selectedRunId)) {
      select.value = selectedRunId;
    }
  }

  function renderPhaseStepper() {
    const run = currentRun;
    const st = run ? run.state : (statusInfo ? statusInfo.state : "idle");
    const phase = run ? run.phase : (statusInfo ? statusInfo.phase : null);

    const steps = [
      el("phase-step-preparing"),
      el("phase-step-warmup"),
      el("phase-step-fine-tuning"),
      el("phase-step-ready"),
    ];
    for (const node of steps) node.className = "phase-step";

    let activeIdx = -1;
    if (st === "running") {
      if (phase === "preparing") activeIdx = 0;
      else if (phase === "warmup") activeIdx = 1;
      else if (phase === "fine_tuning" || phase === "evaluating") activeIdx = 2;
      else activeIdx = 0;
      steps.forEach((node, idx) => {
        if (idx < activeIdx) node.classList.add("is-done");
        else if (idx === activeIdx) node.classList.add("is-active");
      });
    } else if (st === "completed") {
      steps.forEach((node) => node.classList.add("is-done"));
    } else if (st === "cancelled" || st === "failed") {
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
    if (st === "completed") pct = 100;
    else if (statusInfo && statusInfo.run_id === run?.run_id && typeof statusInfo.progress === "number") {
      pct = Math.max(0, Math.min(100, Math.round(statusInfo.progress * 100)));
    } else if (totalEpochs > 0) {
      pct = Math.max(0, Math.min(100, Math.round((currentEpoch / totalEpochs) * 100)));
    }

    el("train-progress-bar").value = pct;
    text("train-progress-pct", `${pct}%`);

    const explanation = run?.phase_explanation
      || statusInfo?.summary
      || (connected
        ? "Dataset inspected. Choose Classroom Demo or Real PyTorch and click Start Training."
        : "Connect with your startup token to inspect dataset splits or run a training session.");
    text("train-phase-text", explanation);

    text("train-epoch-readout", totalEpochs > 0 ? `${currentEpoch} / ${totalEpochs}` : "—");
    const latestEp = run?.epochs?.length ? run.epochs[run.epochs.length - 1] : null;
    const liveAcc = latestEp ? latestEp.val_accuracy : statusInfo?.val_accuracy;
    text("train-live-acc", formatPct(liveAcc));
    const bestEp = bestEpochForRun(run);
    text("train-best-acc", bestEp ? formatPct(bestEp.val_accuracy) : "—");

    const modeBadge = el("training-mode-badge");
    const readyBadge = el("training-ready-badge");
    if (run) {
      modeBadge.hidden = false;
      const isDemo = run.mode === "demo";
      modeBadge.textContent = isDemo ? "Classroom Demo" : "Real PyTorch";
      modeBadge.className = `badge training-pill${isDemo ? " is-demo" : ""}`;
      el("train-demo-banner").hidden = !isDemo;

      readyBadge.hidden = false;
      const bestAcc = bestEp ? bestEp.val_accuracy : liveAcc;
      if (!run.model_ready) {
        readyBadge.textContent = "Preview only";
        readyBadge.className = "badge training-pill";
      } else if (typeof bestAcc === "number" && bestAcc >= READY_ACCURACY_THRESHOLD) {
        readyBadge.textContent = "Checkpoint saved";
        readyBadge.className = "badge training-pill is-ready";
      } else {
        readyBadge.textContent = "Not accurate enough yet";
        readyBadge.className = "badge training-pill is-demo";
      }
    } else {
      modeBadge.hidden = true;
      readyBadge.hidden = true;
      el("train-demo-banner").hidden = true;
    }

    const errBanner = el("train-error-banner");
    if (!notImprovingBanner && errBanner && errBanner.parentNode) {
      notImprovingBanner = document.createElement("p");
      notImprovingBanner.className = "notice warning";
      notImprovingBanner.setAttribute("role", "status");
      notImprovingBanner.textContent = "The AI is not improving yet. Its guesses are no better than chance. A teacher may need to check the settings.";
      notImprovingBanner.hidden = true;
      errBanner.parentNode.insertBefore(notImprovingBanner, errBanner);
    }
    if (notImprovingBanner) {
      notImprovingBanner.hidden = !isStuckAtChance(run);
    }
    if (run && run.error) {
      errBanner.hidden = false;
      errBanner.textContent = run.error;
    } else {
      errBanner.hidden = true;
      errBanner.textContent = "";
    }
  }

  function renderTrackedGallery() {
    const run = currentRun;
    const epochs = Array.isArray(run?.epochs) ? run.epochs : [];
    const tracked = Array.isArray(run?.tracked_samples) ? run.tracked_samples : [];
    const scrubber = el("epoch-scrubber");
    const playBtn = el("scrubber-play");

    if (!epochs.length || !tracked.length) {
      scrubber.disabled = true;
      scrubber.min = "1";
      scrubber.max = "1";
      scrubber.value = "1";
      playBtn.disabled = true;
      stopPlayback();
      text("scrubber-epoch-label", "No epochs yet");
      text("scrubber-metrics", "Start or select a run to scrub through validation drawings across epochs.");
      el("tracked-empty").hidden = false;
      el("tracked-gallery").hidden = true;
      el("tracked-gallery").replaceChildren();
      return;
    }

    if (followLive) {
      scrubEpoch = epochs.length;
    } else {
      scrubEpoch = Math.max(1, Math.min(epochs.length, scrubEpoch));
    }

    scrubber.disabled = false;
    scrubber.min = "1";
    scrubber.max = String(epochs.length);
    scrubber.value = String(scrubEpoch);
    playBtn.disabled = epochs.length < 2;

    const ep = epochs[scrubEpoch - 1];
    const phaseLabel = ep.phase === "warmup" ? "Warm-up" : "Fine-tuning";
    const totalEpochs = plannedTotalEpochs(run) || epochs.length;
    text("scrubber-epoch-label", `Epoch ${ep.epoch} of ${totalEpochs} · ${phaseLabel}`);
    text(
      "scrubber-metrics",
      `Validation accuracy ${formatPct(ep.val_accuracy)} · Train accuracy ${formatPct(ep.train_accuracy)} · Loss ${formatNum(ep.val_loss)}${ep.is_best ? " · Best so far" : ""}`
    );

    const predBySample = new Map();
    for (const sp of ep.sample_predictions || []) {
      predBySample.set(sp.sample_id, sp);
    }

    const summary = run?.dataset_summary || datasetInfo?.dataset_summary;
    const cards = tracked.slice(0, 10).map((sample) => {
      const pred = predBySample.get(sample.sample_id);
      const card = document.createElement("article");
      const isCorrect = Boolean(pred && pred.correct);
      card.className = `sample-card ${isCorrect ? "is-correct" : "is-learning"}`;

      const top = document.createElement("div");
      top.className = "sample-card-top";

      const frame = document.createElement("div");
      frame.className = "sample-thumb-frame";
      const img = document.createElement("img");
      img.alt = `Student drawing of ${sample.display_name || planetLabel(sample.true_label, summary)}`;
      const src = thumbSrc(sample.thumbnail);
      if (src) img.src = src;
      frame.append(img);

      const meta = document.createElement("div");
      meta.className = "sample-meta";

      const trueRow = document.createElement("div");
      trueRow.className = "sample-true";
      trueRow.textContent = sample.display_name || planetLabel(sample.true_label, summary);

      const statusPill = document.createElement("span");
      statusPill.className = `status-tag ${isCorrect ? "ok" : "warn"}`;
      statusPill.textContent = isCorrect ? "Correct" : "Still learning";

      const guessRow = document.createElement("div");
      guessRow.className = "sample-guess";
      guessRow.textContent = pred
        ? `AI guessed: ${planetLabel(pred.predicted_label, summary)} (${formatPct(pred.confidence, 0)})`
        : "No prediction for this epoch";

      meta.append(trueRow, statusPill, guessRow);
      top.append(frame, meta);

      const top3List = document.createElement("ul");
      top3List.className = "sample-top3";
      for (const item of (pred?.top3 || []).slice(0, 3)) {
        const li = document.createElement("li");
        li.className = `conf-row${item.label === sample.true_label ? " is-true" : ""}`;

        const lbl = document.createElement("span");
        lbl.className = "conf-label";
        lbl.textContent = planetLabel(item.label, summary);

        const bar = document.createElement("progress");
        bar.className = "conf-progress";
        bar.max = 100;
        bar.value = Math.round((item.confidence || 0) * 100);

        const pctSpan = document.createElement("span");
        pctSpan.className = "conf-pct";
        pctSpan.textContent = formatPct(item.confidence, 0);

        li.append(lbl, bar, pctSpan);
        top3List.append(li);
      }

      card.append(top, top3List);
      return card;
    });

    el("tracked-empty").hidden = true;
    const gallery = el("tracked-gallery");
    gallery.hidden = false;
    gallery.replaceChildren(...cards);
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

  function drawLineChart(canvas, config) {
    const { ctx, width, height } = prepareCanvas(canvas, 250);
    const bg = tokenColor("--solaria-chart-bg", "#EEF1F8");
    const gridColor = tokenColor("--solaria-chart-grid", "#B7BECE");
    const axisColor = tokenColor("--solaria-chart-axis", "#384056");
    const warmupBg = tokenColor("--solaria-chart-warmup-band", "#DCE6F2");
    const finetuneBg = tokenColor("--solaria-chart-finetune-band", "#DCECE6");

    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, width, height);

    const pad = { left: 46, right: 16, top: 18, bottom: 32 };
    const plotW = Math.max(40, width - pad.left - pad.right);
    const plotH = Math.max(40, height - pad.top - pad.bottom);

    const epochs = config.epochs || [];
    if (!epochs.length) {
      ctx.fillStyle = axisColor;
      ctx.font = "600 12px system-ui, sans-serif";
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
    ctx.font = "600 11px system-ui, sans-serif";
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

      ctx.strokeStyle = series.color;
      ctx.lineWidth = 2.4;
      ctx.beginPath();
      pts.forEach((p, idx) => {
        if (idx === 0) ctx.moveTo(p.x, p.y);
        else ctx.lineTo(p.x, p.y);
      });
      ctx.stroke();

      for (const p of pts) {
        ctx.fillStyle = series.color;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.ep.is_best && series.highlightBest ? 5 : 3.2, 0, Math.PI * 2);
        ctx.fill();
        if (p.ep.is_best && series.highlightBest) {
          ctx.strokeStyle = bg;
          ctx.lineWidth = 1.6;
          ctx.stroke();
        }
        if (config.activeEpoch && p.ep.epoch === config.activeEpoch && series.highlightBest) {
          ctx.strokeStyle = axisColor;
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.arc(p.x, p.y, 7, 0, Math.PI * 2);
          ctx.stroke();
        }
      }
    }
  }

  function renderClassroomAccuracyChart() {
    const run = currentRun;
    const epochs = Array.isArray(run?.epochs) ? run.epochs : [];
    const valColor = tokenColor("--solaria-chart-val", "#0A593B");
    drawLineChart(el("classroom-acc-canvas"), {
      epochs,
      totalEpochs: run?.config?.epochs || epochs.length,
      warmupEpochs: run?.config?.warmup_epochs || 0,
      minY: 0,
      maxY: 1,
      yFormat: (v) => `${Math.round(v * 100)}%`,
      activeEpoch: scrubEpoch,
      emptyText: "Validation accuracy appears after epoch 1 completes.",
      series: [{ color: valColor, getValue: (ep) => ep.val_accuracy, highlightBest: true }],
    });

    if (!epochs.length) {
      text("accuracy-best-callout", "Best: —");
      text("classroom-acc-summary", "Validation accuracy will appear here after the first epoch completes.");
      return;
    }
    const best = (run?.best_epoch != null && epochs.find((ep) => ep.epoch === run.best_epoch))
      || epochs.reduce((acc, ep) => (ep.val_accuracy >= acc.val_accuracy ? ep : acc), epochs[0]);
    text("accuracy-best-callout", `Best: ${formatPct(best.val_accuracy)} (Epoch ${best.epoch})`);
    const latest = epochs[epochs.length - 1];
    text(
      "classroom-acc-summary",
      `Latest epoch ${latest.epoch}: ${formatPct(latest.val_accuracy)} validation accuracy. Best reached ${formatPct(best.val_accuracy)} at epoch ${best.epoch}.`
    );
  }

  function renderDatasetBalance() {
    const summary = currentRun?.dataset_summary || datasetInfo?.dataset_summary;
    const badge = el("dataset-balance-badge");
    const totalsEl = el("dataset-split-totals");
    const listEl = el("dataset-balance-list");

    if (!summary || !Array.isArray(summary.per_class) || !summary.per_class.length) {
      badge.textContent = "No dataset";
      badge.className = "badge";
      text("dataset-balance-note", "Connect to inspect how student drawings are split across Train, Validation, and Test sets.");
      totalsEl.replaceChildren(
        document.createTextNode("Train: — · Validation: — · Test: —")
      );
      listEl.replaceChildren();
      const { ctx, width, height } = prepareCanvas(el("dataset-balance-canvas"), 240);
      ctx.fillStyle = tokenColor("--solaria-chart-bg", "#EEF1F8");
      ctx.fillRect(0, 0, width, height);
      ctx.fillStyle = tokenColor("--solaria-chart-axis", "#384056");
      ctx.font = "600 12px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Dataset split bars load once connected.", width / 2, height / 2);
      return;
    }

    const statusMap = {
      balanced: { label: "Balanced classes", cls: "badge connected" },
      mild_imbalance: { label: "Mild imbalance", cls: "badge training-pill is-demo" },
      severe_imbalance: { label: "Needs more drawings", cls: "badge training-header-badge is-err" },
    };
    const badgeInfo = statusMap[summary.balance_status] || { label: summary.balance_status || "Inspected", cls: "badge" };
    badge.textContent = badgeInfo.label;
    badge.className = badgeInfo.cls;
    text("dataset-balance-note", summary.balance_note || `Total drawings: ${summary.total_images ?? 0}`);

    const splits = summary.splits || { train: 0, val: 0, test: 0 };
    const makeChip = (dotCls, labelText) => {
      const span = document.createElement("span");
      span.className = "split-chip";
      const dot = document.createElement("span");
      dot.className = `split-dot ${dotCls}`;
      span.append(dot, document.createTextNode(labelText));
      return span;
    };
    totalsEl.replaceChildren(
      makeChip("split-dot-train", `Train: ${splits.train ?? 0}`),
      makeChip("split-dot-val", `Validation: ${splits.val ?? 0}`),
      makeChip("split-dot-test", `Test: ${splits.test ?? 0}`),
      document.createTextNode(`Total: ${summary.total_images ?? 0}`)
    );

    const rows = summary.per_class;
    listEl.replaceChildren(...rows.map((row) => {
      const li = document.createElement("li");
      li.textContent = `${row.display_name || planetLabel(row.label, summary)}: ${row.train} train, ${row.val} val, ${row.test} test (${row.total} total)`;
      return li;
    }));

    const rowHeight = 23;
    const canvasHeight = Math.max(200, rows.length * rowHeight + 16);
    const { ctx, width, height } = prepareCanvas(el("dataset-balance-canvas"), canvasHeight);
    const bg = tokenColor("--solaria-chart-bg", "#EEF1F8");
    const axisColor = tokenColor("--solaria-chart-axis", "#384056");
    const trainColor = tokenColor("--solaria-split-train", "#136B82");
    const valColor = tokenColor("--solaria-split-val", "#186E4C");
    const testColor = tokenColor("--solaria-split-test", "#555E74");

    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, width, height);

    const labelW = 88;
    const countW = 68;
    const barMaxW = Math.max(60, width - labelW - countW - 14);
    const maxTotal = Math.max(1, ...rows.map((r) => Number(r.total || (r.train + r.val + r.test) || 1)));

    ctx.font = "600 11.5px system-ui, sans-serif";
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
      return { title, origThumb, variants };
    });
  }

  function renderPreprocessingAndAugmentations() {
    const summary = currentRun?.dataset_summary || datasetInfo?.dataset_summary;
    const rawSteps = Array.isArray(summary?.preprocessing_steps) && summary.preprocessing_steps.length
      ? summary.preprocessing_steps
      : DEFAULT_STEPS;

    el("preprocessing-strip").replaceChildren(...rawSteps.slice(0, 5).map((step, idx) => {
      const li = document.createElement("li");
      li.className = "pipeline-step well";

      const num = document.createElement("span");
      num.className = "step-num";
      num.textContent = String(idx + 1);

      const title = document.createElement("strong");
      title.className = "step-title";
      const desc = document.createElement("span");
      desc.className = "step-desc";

      if (typeof step === "string") {
        title.textContent = `Step ${idx + 1}`;
        desc.textContent = step;
      } else {
        title.textContent = step.title || step.name || step.step || `Step ${idx + 1}`;
        desc.textContent = step.description || step.detail || step.caption || "";
      }

      li.append(num, title, desc);
      return li;
    }));

    const augList = normalizeAugExamples(summary?.augmentation_examples, summary);
    const showcase = el("augmentation-showcase");
    if (!augList.length) {
      el("aug-empty").hidden = false;
      showcase.hidden = true;
      showcase.replaceChildren();
      return;
    }

    el("aug-empty").hidden = true;
    showcase.hidden = false;
    showcase.replaceChildren(...augList.map((group) => {
      const row = document.createElement("article");
      row.className = "aug-row well";

      const heading = document.createElement("div");
      heading.className = "aug-row-title";
      heading.textContent = group.title;

      const frames = document.createElement("div");
      frames.className = "aug-frames";

      const makeFrame = (thumb, captionText, isOrig) => {
        const item = document.createElement("div");
        item.className = `aug-frame-item${isOrig ? " is-original" : ""}`;
        const img = document.createElement("img");
        img.alt = `${group.title}: ${captionText}`;
        const src = thumbSrc(thumb);
        if (src) img.src = src;
        const cap = document.createElement("span");
        cap.className = "aug-caption";
        cap.textContent = captionText;
        item.append(img, cap);
        return item;
      };

      frames.append(makeFrame(group.origThumb, "Original drawing", true));
      for (const variant of group.variants) {
        frames.append(makeFrame(variant.thumbnail, variant.caption, false));
      }

      row.append(heading, frames);
      return row;
    }));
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
        { color: trainColor, getValue: (ep) => ep.train_loss },
        { color: valLossColor, getValue: (ep) => ep.val_loss },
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
        { color: trainColor, getValue: (ep) => ep.train_accuracy },
        { color: valAccColor, getValue: (ep) => ep.val_accuracy, highlightBest: true },
        { color: f1Color, getValue: (ep) => ep.val_macro_f1 },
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
      th.textContent = name.slice(0, 4);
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
      inspector.textContent = `True ${trueName} predicted as ${predName}: ${count} ${count === 1 ? "sample" : "samples"}${pct}`;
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
    const summary = run?.dataset_summary || datasetInfo?.dataset_summary;
    const evalData = run?.latest_evaluation || null;

    renderConfusionMatrix(evalData, summary);

    const covBody = el("coverage-tbody");
    const covRows = Array.isArray(evalData?.coverage_vs_accuracy) ? evalData.coverage_vs_accuracy : [];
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
        c2.textContent = formatPct(row.accepted_fraction, 1);
        const c3 = document.createElement("td");
        c3.className = "num";
        c3.textContent = formatPct(row.accepted_accuracy, 1);
        tr.append(c1, c2, c3);
        return tr;
      }));
    }

    const pcBody = el("per-class-tbody");
    const pcRows = Array.isArray(evalData?.per_class) ? evalData.per_class : [];
    if (!pcRows.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 6;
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
          { text: formatPct(row.accuracy), num: true },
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

    const mistakes = Array.isArray(evalData?.misclassified_samples) ? evalData.misclassified_samples : [];
    text("misclassified-count", `${mistakes.length} ${mistakes.length === 1 ? "mistake" : "mistakes"}`);
    const misGrid = el("misclassified-grid");
    if (!mistakes.length) {
      el("misclassified-empty").hidden = false;
      misGrid.hidden = true;
      misGrid.replaceChildren();
    } else {
      el("misclassified-empty").hidden = true;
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

    const warnings = Array.isArray(env.dataset_warnings) && env.dataset_warnings.length
      ? env.dataset_warnings
      : (Array.isArray(datasetInfo?.dataset_summary?.warnings) ? datasetInfo.dataset_summary.warnings : []);
    if (!warnings.length) {
      const li = document.createElement("li");
      li.textContent = "No dataset warnings.";
      el("dev-warnings-list").replaceChildren(li);
    } else {
      el("dev-warnings-list").replaceChildren(...warnings.map((w) => {
        const li = document.createElement("li");
        li.textContent = String(w);
        return li;
      }));
    }
  }

  function renderAll() {
    updateHeaderBadges();
    updateControls();
    renderRunSelector();
    renderPhaseStepper();
    renderTrackedGallery();
    renderClassroomAccuracyChart();
    renderDatasetBalance();
    renderPreprocessingAndAugmentations();
    renderDeveloperCharts();
    renderDeveloperTablesAndDetails();
  }

  function scheduleChartRedraw() {
    if (activeTab !== "training") return;
    requestAnimationFrame(() => {
      if (audience === "classroom") {
        renderClassroomAccuracyChart();
        renderDatasetBalance();
      } else {
        renderDeveloperCharts();
      }
    });
  }

  function setAudience(mode) {
    audience = mode === "developer" ? "developer" : "classroom";
    const isDev = audience === "developer";
    el("view-classroom").setAttribute("aria-pressed", String(!isDev));
    el("view-developer").setAttribute("aria-pressed", String(isDev));
    el("panel-classroom").hidden = isDev;
    el("panel-developer").hidden = !isDev;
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

    if (dsRes.status === "fulfilled") {
      datasetInfo = dsRes.value;
      applyDatasetDefaults();
    }
    if (runsRes.status === "fulfilled") {
      runsList = Array.isArray(runsRes.value.runs) ? runsRes.value.runs : [];
      const activeId = runsRes.value.active_run_id;
      if (activeId) {
        selectedRunId = activeId;
        followLive = true;
        el("scrubber-follow").checked = true;
      } else if (!selectedRunId && runsList.length) {
        selectedRunId = runsList[0].run_id;
      }
    }
    if (statusRes.status === "fulfilled") {
      statusInfo = statusRes.value;
      if (statusInfo.run_id && statusInfo.state === "running") {
        selectedRunId = statusInfo.run_id;
      }
    }
    if (selectedRunId) {
      try {
        await fetchRunDetail(selectedRunId, capturedGen);
      } catch (_err) {
        // Keep partial dataset/status view if single run fetch fails
      }
    }
    renderAll();
    schedulePoll();
  }

  async function pollTick(capturedGen) {
    if (!bridge || !connected || capturedGen !== sessionGen) return;
    try {
      const nextStatus = await bridge.request("/v1/training/status");
      if (!connected || capturedGen !== sessionGen) return;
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
      if (connected && capturedGen === sessionGen) renderAll();
    } catch (_err) {
      // Background polling avoids noisy notice overrides; 401 is handled by bridge.request
    } finally {
      if (connected && capturedGen === sessionGen) schedulePoll();
    }
  }

  el("view-classroom").addEventListener("click", () => setAudience("classroom"));
  el("view-developer").addEventListener("click", () => setAudience("developer"));

  el("train-refresh").addEventListener("click", async () => {
    if (!connected || !bridge) return;
    const capturedGen = sessionGen;
    try {
      await loadInitial(capturedGen);
    } catch (error) {
      bridge.notify(error.message || "Failed to refresh training state.", "error");
    }
  });

  el("train-run-select").addEventListener("change", async () => {
    const nextId = el("train-run-select").value;
    if (!nextId || !connected || !bridge) return;
    selectedRunId = nextId;
    const isLive = Boolean(statusInfo && statusInfo.state === "running" && statusInfo.run_id === nextId);
    followLive = isLive;
    el("scrubber-follow").checked = isLive;
    stopPlayback();
    const capturedGen = sessionGen;
    try {
      await fetchRunDetail(nextId, capturedGen);
      scrubEpoch = currentRun?.epochs?.length || 1;
      renderAll();
    } catch (error) {
      bridge.notify(error.message || "Could not load selected training run.", "error");
    }
  });

  el("train-start-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!connected || !bridge || startingOrStopping) return;
    const epochs = Math.max(1, Math.min(30, parseInt(el("train-epochs").value, 10) || 10));
    const warmup = Math.max(0, Math.min(epochs, parseInt(el("train-warmup").value, 10) || 0));
    const batchSize = Math.max(2, Math.min(64, parseInt(el("train-batch-size").value, 10) || 16));
    const seed = parseInt(el("train-seed").value, 10);
    const payload = {
      mode: el("train-mode").value === "real" ? "real" : "demo",
      epochs,
      warmup_epochs: warmup,
      batch_size: batchSize,
      backbone: el("train-backbone").value || "mobilenet_v3_small",
      seed: Number.isFinite(seed) ? seed : 42,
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
      if (result.status) statusInfo = result.status;
      if (result.run) {
        currentRun = result.run;
        selectedRunId = result.run.run_id;
      }
      followLive = true;
      el("scrubber-follow").checked = true;
      stopPlayback();
      const runsRes = await bridge.request("/v1/training/runs");
      if (connected && capturedGen === sessionGen) {
        runsList = Array.isArray(runsRes.runs) ? runsRes.runs : [];
        renderAll();
        schedulePoll();
        bridge.notify(`Started ${payload.mode === "real" ? "Real PyTorch" : "Classroom Demo"} training.`, "success");
      }
    } catch (error) {
      bridge.notify(error.message || "Could not start training.", "error");
    } finally {
      startingOrStopping = false;
      updateControls();
    }
  });

  el("train-stop-btn").addEventListener("click", async () => {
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
      if (result.status) statusInfo = result.status;
      if (selectedRunId) await fetchRunDetail(selectedRunId, capturedGen);
      renderAll();
      schedulePoll();
      bridge.notify("Training stop requested.", "warning");
    } catch (error) {
      bridge.notify(error.message || "Could not stop training.", "error");
    } finally {
      startingOrStopping = false;
      updateControls();
    }
  });

  el("epoch-scrubber").addEventListener("input", () => {
    stopPlayback();
    followLive = false;
    el("scrubber-follow").checked = false;
    scrubEpoch = parseInt(el("epoch-scrubber").value, 10) || 1;
    renderTrackedGallery();
    renderClassroomAccuracyChart();
  });

  el("scrubber-follow").addEventListener("change", () => {
    followLive = el("scrubber-follow").checked;
    if (followLive) {
      stopPlayback();
      renderTrackedGallery();
      renderClassroomAccuracyChart();
    }
  });

  el("scrubber-play").addEventListener("click", () => {
    const epochs = currentRun?.epochs || [];
    if (epochs.length < 2) return;
    if (playTimer) {
      stopPlayback();
      return;
    }
    followLive = false;
    el("scrubber-follow").checked = false;
    if (scrubEpoch >= epochs.length) scrubEpoch = 1;
    text("scrubber-play", "Pause");
    renderTrackedGallery();
    renderClassroomAccuracyChart();
    playTimer = setInterval(() => {
      const total = currentRun?.epochs?.length || 0;
      if (total < 2) {
        stopPlayback();
        return;
      }
      scrubEpoch = scrubEpoch >= total ? 1 : scrubEpoch + 1;
      renderTrackedGallery();
      renderClassroomAccuracyChart();
    }, 750);
  });

  window.addEventListener("resize", scheduleChartRedraw);

  window.SolariaTraining = {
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
      followLive = true;
      el("scrubber-follow").checked = true;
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
      scrubEpoch = 1;
      followLive = true;
      el("scrubber-follow").checked = true;
      renderAll();
    },
    onTabChange(tabName) {
      activeTab = tabName === "training" ? "training" : "scans";
      if (activeTab === "training") {
        scheduleChartRedraw();
        if (connected) {
          if (!datasetInfo) loadInitial(sessionGen);
          else pollTick(sessionGen);
        }
      }
    },
  };

  renderAll();
})();
