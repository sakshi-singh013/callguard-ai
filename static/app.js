const state = {
  activeMode: "audio",
  selectedAudioFile: null,
  batchAudioFiles: [],
  lastBatchData: null,
  recordedBlob: null,
  mediaRecorder: null,
  recordChunks: [],
  recordTimerId: null,
  recordSeconds: 0,
  micAnimId: null,
  rulesData: {},
  samples: [],
  historyItems: [],
  historyFilter: "ALL",
  currentReport: null,
  envKeyConfigured: false,
};

const SESSION_KEY_STORAGE = "callguard_session_gemini_key";

// Helpers
const $ = (id) => document.getElementById(id);

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function getSessionApiKey() {
  return sessionStorage.getItem(SESSION_KEY_STORAGE) || "";
}

function buildApiHeaders(extra = {}) {
  const headers = { ...extra };
  const sessionKey = getSessionApiKey();
  if (sessionKey) {
    headers["X-Gemini-Api-Key"] = sessionKey;
  }
  return headers;
}

// Init
document.addEventListener("DOMContentLoaded", async () => {
  bindNavigation();
  bindModeTabs();
  bindAudioUpload();
  bindBatchUpload();
  bindVoiceRecorder();
  bindApiKeyModal();
  bindActions();

  await Promise.all([loadHealth(), loadRules(), loadSamples(), loadHistory()]);
});

// Navigation
function bindNavigation() {
  document.querySelectorAll("[data-view]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      switchView(btn.dataset.view);
    });
  });
}

function switchView(viewName) {
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === viewName);
  });
  document.querySelectorAll(".view-section").forEach((sec) => {
    sec.classList.toggle("active", sec.id === `view-${viewName}`);
  });
  if (viewName === "history") loadHistory();
  if (viewName === "rules") renderRulebook();
}

// Mode Tabs
function bindModeTabs() {
  document.querySelectorAll(".mode-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      state.activeMode = tab.dataset.mode;
      document.querySelectorAll(".mode-tab").forEach((t) => t.classList.toggle("active", t === tab));
      document.querySelectorAll(".mode-pane").forEach((p) => {
        p.classList.toggle("active", p.id === `mode-${state.activeMode}`);
      });
      hideError();
    });
  });
}

// Health & API Key Modal
async function loadHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    state.envKeyConfigured = Boolean(data.gemini_configured);
    if (data.default_model) {
      const select = $("modelSelect");
      const exists = Array.from(select.options).some((o) => o.value === data.default_model);
      if (!exists) {
        const opt = document.createElement("option");
        opt.value = data.default_model;
        opt.textContent = data.default_model;
        select.prepend(opt);
      }
      select.value = data.default_model;
    }
    updateApiStatusPill();
  } catch {
    $("apiKeyStatusLabel").textContent = "Server Offline";
  }
}

function updateApiStatusPill() {
  const pill = $("apiKeyStatusBtn");
  const label = $("apiKeyStatusLabel");
  const hasSession = Boolean(getSessionApiKey());
  if (state.envKeyConfigured || hasSession) {
    pill.classList.add("ready");
    label.textContent = hasSession ? "Gemini Ready (Session)" : "Gemini Ready (.env)";
  } else {
    pill.classList.remove("ready");
    label.textContent = "Set Gemini API Key";
  }
}

function bindApiKeyModal() {
  $("apiKeyStatusBtn").addEventListener("click", () => {
    $("sessionApiKeyInput").value = getSessionApiKey();
    $("apiKeyModal").classList.remove("hidden");
  });
  $("closeModalBtn").addEventListener("click", () => $("apiKeyModal").classList.add("hidden"));
  $("saveSessionKeyBtn").addEventListener("click", () => {
    const val = $("sessionApiKeyInput").value.trim();
    if (val) sessionStorage.setItem(SESSION_KEY_STORAGE, val);
    else sessionStorage.removeItem(SESSION_KEY_STORAGE);
    updateApiStatusPill();
    $("apiKeyModal").classList.add("hidden");
  });
  $("clearSessionKeyBtn").addEventListener("click", () => {
    sessionStorage.removeItem(SESSION_KEY_STORAGE);
    $("sessionApiKeyInput").value = "";
    updateApiStatusPill();
    $("apiKeyModal").classList.add("hidden");
  });
}

// Rules & Samples
async function loadRules() {
  const res = await fetch("/api/rules");
  state.rulesData = await res.json();

  const deptSelect = $("departmentSelect");
  const rbSelect = $("rulebookDeptSelect");
  const prevDept = deptSelect.value;
  const prevRb = rbSelect.value;

  deptSelect.innerHTML = "";
  rbSelect.innerHTML = "";

  Object.entries(state.rulesData).forEach(([key, dept]) => {
    const opt1 = new Option(dept.name, key);
    const opt2 = new Option(dept.name, key);
    deptSelect.add(opt1);
    rbSelect.add(opt2);
  });

  if (prevDept && state.rulesData[prevDept]) deptSelect.value = prevDept;
  if (prevRb && state.rulesData[prevRb]) rbSelect.value = prevRb;

  renderRulebook();
}

async function loadSamples() {
  const res = await fetch("/api/samples");
  state.samples = await res.json();
  const container = $("sampleButtons");
  container.innerHTML = "";

  state.samples.forEach((sample) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "sample-pill";
    btn.textContent = sample.title;
    btn.addEventListener("click", () => {
      $("transcriptInput").value = sample.transcript;
      if (state.rulesData[sample.department]) {
        $("departmentSelect").value = sample.department;
      }
    });
    container.appendChild(btn);
  });
}

// Audio File Upload & Canvas Waveform
function bindAudioUpload() {
  const dropZone = $("dropZone");
  const fileInput = $("audioFileInput");

  fileInput.addEventListener("change", (e) => {
    if (e.target.files.length) handleAudioFile(e.target.files[0]);
  });

  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    if (e.dataTransfer.files.length) handleAudioFile(e.dataTransfer.files[0]);
  });

  $("clearAudioBtn").addEventListener("click", () => {
    state.selectedAudioFile = null;
    fileInput.value = "";
    $("audioPreviewBox").classList.add("hidden");
    $("dropZone").classList.remove("hidden");
  });
}

function bindBatchUpload() {
  const dropZone = $("batchDropZone");
  const fileInput = $("batchFileInput");

  fileInput.addEventListener("change", (e) => {
    if (e.target.files.length) {
      handleBatchFiles(e.target.files);
      fileInput.value = "";
    }
  });

  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    if (e.dataTransfer.files.length) handleBatchFiles(e.dataTransfer.files);
  });

  $("clearBatchBtn").addEventListener("click", () => {
    state.batchAudioFiles = [];
    fileInput.value = "";
    renderBatchQueue();
  });
}

function handleBatchFiles(fileList) {
  const incoming = Array.from(fileList);
  const existingKeys = new Set(state.batchAudioFiles.map((f) => `${f.name}:${f.size}`));
  for (const file of incoming) {
    if (state.batchAudioFiles.length >= 10) break;
    const key = `${file.name}:${file.size}`;
    if (!existingKeys.has(key)) {
      state.batchAudioFiles.push(file);
      existingKeys.add(key);
    }
  }
  renderBatchQueue();
}

function renderBatchQueue() {
  const files = state.batchAudioFiles;
  const box = $("batchQueueBox");
  const listEl = $("batchFileList");
  listEl.innerHTML = "";

  if (!files.length) {
    box.classList.add("hidden");
    return;
  }

  $("batchQueueCount").textContent = `${files.length} file${files.length === 1 ? "" : "s"} queued (max 10)`;
  box.classList.remove("hidden");

  files.forEach((f, idx) => {
    const row = document.createElement("div");
    row.className = "batch-file-row";
    row.innerHTML = `
      <span>${idx + 1}. ${escapeHtml(f.name)} (${(f.size / 1024).toFixed(1)} KB)</span>
      <button type="button" class="btn-text-danger">Remove</button>
    `;
    row.querySelector("button").addEventListener("click", () => {
      state.batchAudioFiles.splice(idx, 1);
      renderBatchQueue();
    });
    listEl.appendChild(row);
  });
}

async function handleAudioFile(file) {
  state.selectedAudioFile = file;
  $("audioFileName").textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
  $("dropZone").classList.add("hidden");
  $("audioPreviewBox").classList.remove("hidden");

  const url = URL.createObjectURL(file);
  $("audioPlayer").src = url;
  await drawStaticWaveform(file, $("waveformCanvas"));
}

async function drawStaticWaveform(file, canvas) {
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);

  try {
    const arrayBuffer = await file.arrayBuffer();
    const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const audioBuffer = await audioCtx.decodeAudioData(arrayBuffer);
    const data = audioBuffer.getChannelData(0);
    const bars = 68;
    const step = Math.max(1, Math.floor(data.length / bars));
    const barWidth = canvas.width / bars;

    for (let i = 0; i < bars; i++) {
      let peak = 0;
      for (let j = 0; j < step; j++) {
        const val = Math.abs(data[i * step + j] || 0);
        if (val > peak) peak = val;
      }
      const barHeight = Math.max(4, peak * (canvas.height - 10));
      const x = i * barWidth + 1;
      const y = (canvas.height - barHeight) / 2;
      ctx.fillStyle = i % 3 === 0 ? "#38BDF8" : "#2EE6A6";
      ctx.fillRect(x, y, Math.max(2, barWidth - 2), barHeight);
    }
    audioCtx.close();
  } catch {
    // Fallback decorative bars if browser cannot decode exotic container
    const bars = 56;
    const barWidth = canvas.width / bars;
    for (let i = 0; i < bars; i++) {
      const h = 10 + Math.abs(Math.sin(i * 0.45)) * 34;
      ctx.fillStyle = "#2EE6A6";
      ctx.fillRect(i * barWidth + 2, (canvas.height - h) / 2, Math.max(2, barWidth - 3), h);
    }
  }
}

// Live Microphone Recorder
function bindVoiceRecorder() {
  $("recordStartBtn").addEventListener("click", startRecording);
  $("recordStopBtn").addEventListener("click", stopRecording);
  drawIdleMicBars();
}

function drawIdleMicBars() {
  const canvas = $("micCanvas");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const bars = 48;
  const w = canvas.width / bars;
  for (let i = 0; i < bars; i++) {
    ctx.fillStyle = "rgba(46, 230, 166, 0.28)";
    ctx.fillRect(i * w + 2, canvas.height / 2 - 3, Math.max(2, w - 4), 6);
  }
}

async function startRecording() {
  hideError();
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    state.recordChunks = [];
    state.recordedBlob = null;
    state.recordSeconds = 0;
    $("recordedAudioPlayer").classList.add("hidden");

    const mediaRecorder = new MediaRecorder(stream);
    state.mediaRecorder = mediaRecorder;

    mediaRecorder.ondataavailable = (e) => {
      if (e.data.size > 0) state.recordChunks.push(e.data);
    };
    mediaRecorder.onstop = () => {
      stream.getTracks().forEach((t) => t.stop());
      cancelAnimationFrame(state.micAnimId);
      drawIdleMicBars();
      const blob = new Blob(state.recordChunks, { type: mediaRecorder.mimeType || "audio/webm" });
      state.recordedBlob = blob;
      const player = $("recordedAudioPlayer");
      player.src = URL.createObjectURL(blob);
      player.classList.remove("hidden");
      $("recordStatusText").textContent = "Recording captured! Click 'Run Compliance Audit' below.";
    };

    // Live audio visualizer
    const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const source = audioCtx.createMediaStreamSource(stream);
    const analyser = audioCtx.createAnalyser();
    analyser.fftSize = 64;
    source.connect(analyser);
    const dataArray = new Uint8Array(analyser.frequencyBinCount);
    const canvas = $("micCanvas");
    const ctx = canvas.getContext("2d");

    const renderFrame = () => {
      state.micAnimId = requestAnimationFrame(renderFrame);
      analyser.getByteFrequencyData(dataArray);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const barW = canvas.width / dataArray.length;
      dataArray.forEach((val, i) => {
        const h = Math.max(4, (val / 255) * (canvas.height - 10));
        ctx.fillStyle = val > 150 ? "#FF4D6A" : "#2EE6A6";
        ctx.fillRect(i * barW + 2, (canvas.height - h) / 2, Math.max(3, barW - 3), h);
      });
    };
    renderFrame();

    mediaRecorder.start();
    $("recordStartBtn").classList.add("hidden");
    $("recordStopBtn").classList.remove("hidden");
    $("recordStatusText").textContent = "Recording live call audio... Speak Agent & Customer turns.";
    $("recordTimer").textContent = "00:00";

    state.recordTimerId = setInterval(() => {
      state.recordSeconds += 1;
      const mins = String(Math.floor(state.recordSeconds / 60)).padStart(2, "0");
      const secs = String(state.recordSeconds % 60).padStart(2, "0");
      $("recordTimer").textContent = `${mins}:${secs}`;
    }, 1000);
  } catch (err) {
    showError("Microphone access denied or unavailable. You can still upload an audio file or paste a transcript.");
  }
}

function stopRecording() {
  clearInterval(state.recordTimerId);
  if (state.mediaRecorder && state.mediaRecorder.state !== "inactive") {
    state.mediaRecorder.stop();
  }
  $("recordStopBtn").classList.add("hidden");
  $("recordStartBtn").classList.remove("hidden");
}

// Main Audit Execution
function bindActions() {
  $("runAuditBtn").addEventListener("click", runAudit);

  $("previewSampleReportBtn").addEventListener("click", async () => {
    hideError();
    const res = await fetch("/api/demo-preview");
    const data = await res.json();
    renderReport(data);
  });

  $("exportJsonBtn").addEventListener("click", () => {
    if (!state.currentReport) return;
    const blob = new Blob([JSON.stringify(state.currentReport, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `callguard-audit-${state.currentReport.audit_id || "preview"}.json`;
    a.click();
    URL.revokeObjectURL(url);
  });

  // History Filters
  document.querySelectorAll(".filter-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.historyFilter = btn.dataset.risk;
      document.querySelectorAll(".filter-btn").forEach((b) => b.classList.toggle("active", b === btn));
      renderHistoryList();
    });
  });

  // Rulebook events
  $("rulebookDeptSelect").addEventListener("change", renderRulebook);
  $("addRuleForm").addEventListener("submit", handleAddRule);
}

function showError(msg) {
  const banner = $("errorBanner");
  banner.textContent = msg;
  banner.classList.remove("hidden");
}

function hideError() {
  $("errorBanner").classList.add("hidden");
}

function setProgressStep(stepNum) {
  const box = $("pipelineProgress");
  box.classList.remove("hidden");
  box.querySelectorAll(".progress-step").forEach((el) => {
    const s = Number(el.dataset.step);
    el.classList.toggle("done", s < stepNum);
    el.classList.toggle("active", s === stepNum);
  });
}

async function runAudit() {
  hideError();
  const department = $("departmentSelect").value;
  const model = $("modelSelect").value;
  const btn = $("runAuditBtn");

  try {
    btn.disabled = true;
    setProgressStep(1);

    let response;
    if (state.activeMode === "text") {
      const transcript = $("transcriptInput").value.trim();
      if (!transcript) {
        throw new Error("Please paste a call transcript or click one of the demo call presets.");
      }
      setProgressStep(2);
      response = await fetch("/api/audit/text", {
        method: "POST",
        headers: buildApiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          transcript,
          department,
          source_name: "Transcript Audit",
          enable_pii_masking: $("piiMaskToggle").checked,
          model,
        }),
      });
    } else if (state.activeMode === "batch") {
      if (!state.batchAudioFiles.length) {
        throw new Error("Please select up to 10 audio recordings for batch auditing.");
      }
      const formData = new FormData();
      state.batchAudioFiles.forEach((file) => formData.append("files", file));
      formData.append("department", department);
      formData.append("model", model);

      setProgressStep(2);
      response = await fetch("/api/audit/batch-audio", {
        method: "POST",
        headers: buildApiHeaders(),
        body: formData,
      });
    } else {
      const audioFile =
        state.activeMode === "audio"
          ? state.selectedAudioFile
          : state.recordedBlob
          ? new File([state.recordedBlob], "live-mic-recording.webm", {
              type: state.recordedBlob.type || "audio/webm",
            })
          : null;

      if (!audioFile) {
        throw new Error(
          state.activeMode === "audio"
            ? "Please drop or select an audio file (.mp3, .wav, .m4a, .webm)."
            : "Please record a voice sample first before running the audit."
        );
      }

      const formData = new FormData();
      formData.append("file", audioFile);
      formData.append("department", department);
      formData.append("model", model);

      setProgressStep(2);
      response = await fetch("/api/audit/audio", {
        method: "POST",
        headers: buildApiHeaders(),
        body: formData,
      });
    }

    setProgressStep(3);
    const rawText = await response.text();
    let data = null;
    if (rawText) {
      try {
        data = JSON.parse(rawText);
      } catch {
        data = null;
      }
    }

    if (!response.ok) {
      const detail = (data && data.detail) || rawText.slice(0, 180) || `Server returned HTTP ${response.status}.`;
      throw new Error(detail);
    }
    if (!data) {
      throw new Error("Server closed the connection before finishing (timeout). Try 'gemini-3.5-flash-lite' or retry.");
    }

    if (state.activeMode === "batch") {
      renderBatchResults(data);
    } else {
      state.lastBatchData = null;
      renderReport(data, false);
    }
    await loadHistory();
  } catch (err) {
    showError(err.message);
  } finally {
    btn.disabled = false;
    $("pipelineProgress").classList.add("hidden");
  }
}

function renderBatchResults(batchData) {
  state.lastBatchData = batchData;
  $("emptyReportState").classList.add("hidden");
  $("reportContainer").classList.add("hidden");
  $("batchResultsContainer").classList.remove("hidden");

  $("batchSummaryMeta").textContent = `${batchData.succeeded}/${batchData.total_files} succeeded`;
  $("batchTotalVal").textContent = String(batchData.total_files ?? 0);
  $("batchAvgVal").textContent = batchData.succeeded ? `${batchData.avg_score}/100` : "—";
  $("batchHighVal").textContent = String(batchData.high_risk_count ?? 0);

  const listEl = $("batchTriageList");
  listEl.innerHTML = "";

  (batchData.results || []).forEach((item) => {
    const card = document.createElement("div");
    card.className = "batch-result-card";
    if (item.status === "ok" && item.report) {
      const rep = item.report;
      const riskyCount = (rep.analysis?.promises || []).filter(
        (p) => p.risk_flag === "UNAUTHORIZED" || p.risk_flag === "NEEDS_APPROVAL"
      ).length;
      card.innerHTML = `
        <div class="batch-result-info">
          <h4>${escapeHtml(item.source_name)}</h4>
          <p>${escapeHtml(rep.analysis?.call_summary || "")}</p>
        </div>
        <div class="batch-result-actions">
          <span class="mono-badge subtle">${riskyCount} flagged promises</span>
          <span class="risk-badge risk-${escapeHtml(rep.risk_level)}">${rep.compliance_score}/100 · ${escapeHtml(rep.risk_level)}</span>
          <button class="btn-ghost-sm open-batch-report-btn" type="button">View Full Report →</button>
        </div>
      `;
      card.querySelector(".open-batch-report-btn").addEventListener("click", () => {
        renderReport(rep, true);
      });
    } else {
      card.innerHTML = `
        <div class="batch-result-info">
          <h4>${escapeHtml(item.source_name)}</h4>
          <p>${escapeHtml(item.error || "Failed to audit this file")}</p>
        </div>
        <div class="batch-result-actions">
          <span class="risk-badge risk-HIGH">ERROR</span>
        </div>
      `;
    }
    listEl.appendChild(card);
  });
}

// Render Scorecard Report
function renderReport(report, fromBatch = false) {
  state.currentReport = report;
  $("emptyReportState").classList.add("hidden");
  $("batchResultsContainer").classList.add("hidden");
  $("reportContainer").classList.remove("hidden");

  const backBtn = $("backToBatchBtn");
  if (fromBatch && state.lastBatchData) {
    backBtn.classList.remove("hidden");
    backBtn.onclick = () => renderBatchResults(state.lastBatchData);
  } else {
    backBtn.classList.add("hidden");
  }

  $("reportModeBadge").textContent = String(report.input_mode || "TEXT").toUpperCase();
  $("reportDeptBadge").textContent = report.department;
  $("reportTitle").textContent = report.source_name || "Call Audit Summary";
  $("reportModelTag").textContent = report.model_used;

  const piiBadge = $("reportPiiBadge");
  if (report.pii_masked_count > 0) {
    piiBadge.textContent = `PII Masked: ${report.pii_masked_count} (${(report.pii_types || []).join(", ")})`;
    piiBadge.classList.remove("hidden");
  } else {
    piiBadge.classList.add("hidden");
  }

  // Animated Gauge
  const score = Math.max(0, Math.min(100, Number(report.compliance_score || 0)));
  const arcLen = 245;
  const offset = arcLen - (score / 100) * arcLen;
  const arc = $("gaugeArc");
  const color = score >= 80 ? "#2EE6A6" : score >= 50 ? "#FFB020" : "#FF4D6A";
  arc.style.stroke = color;
  arc.style.strokeDashoffset = String(offset);
  $("scoreNumber").textContent = String(score);

  const riskBadge = $("riskBadge");
  riskBadge.className = `risk-badge risk-${report.risk_level}`;
  riskBadge.textContent = `${report.risk_level} RISK`;

  const analysis = report.analysis || {};
  $("reportSummaryText").textContent = analysis.call_summary || "";

  const mood = analysis.mood || {};
  $("moodStart").textContent = mood.start_mood || "Neutral";
  $("moodEnd").textContent = mood.end_mood || "Neutral";
  $("moodShiftSummary").textContent = mood.shift_summary || "";

  // Score Breakdown
  const breakdownEl = $("scoreBreakdownList");
  breakdownEl.innerHTML = "";
  const deductions = report.score_breakdown || [];
  if (deductions.length === 0) {
    breakdownEl.innerHTML = `<span class="deduction-chip clean">100 / 100 — Zero compliance or promise deductions</span>`;
  } else {
    deductions.forEach((d) => {
      const chip = document.createElement("span");
      chip.className = "deduction-chip";
      chip.textContent = `${d.points} pts · ${d.label}`;
      breakdownEl.appendChild(chip);
    });
  }

  // Rule Evaluations
  const rulesEl = $("rulesEvaluationList");
  rulesEl.innerHTML = "";
  (analysis.rule_evaluations || []).forEach((ev) => {
    const card = document.createElement("div");
    card.className = "eval-card";
    card.innerHTML = `
      <div class="eval-top">
        <strong>${escapeHtml(ev.rule_id)} · ${escapeHtml(ev.rule_title)}</strong>
        <span class="status-tag tag-${escapeHtml(ev.status)}">${escapeHtml(ev.status)}</span>
      </div>
      <p class="eval-reason">${escapeHtml(ev.reasoning)}</p>
      <div class="quote-snippet">"${escapeHtml(ev.evidence_quote)}"</div>
    `;
    card.addEventListener("click", () => highlightEvidenceInTranscript(ev.evidence_quote));
    rulesEl.appendChild(card);
  });

  // Promises
  const promisesEl = $("promisesList");
  promisesEl.innerHTML = "";
  const promises = analysis.promises || [];
  if (promises.length === 0) {
    promisesEl.innerHTML = `<p class="hint-text">No explicit promises or commitments detected in this call.</p>`;
  } else {
    promises.forEach((p) => {
      const card = document.createElement("div");
      card.className = "promise-card";
      card.innerHTML = `
        <div class="eval-top">
          <strong>${escapeHtml(p.made_by)}: ${escapeHtml(p.promise_text)}</strong>
          <span class="status-tag tag-${escapeHtml(p.risk_flag)}">${escapeHtml(p.risk_flag.replace("_", " "))}</span>
        </div>
        <p class="eval-reason">${escapeHtml(p.reason)}</p>
        <div class="quote-snippet">"${escapeHtml(p.evidence_quote)}"</div>
      `;
      card.addEventListener("click", () => highlightEvidenceInTranscript(p.evidence_quote));
      promisesEl.appendChild(card);
    });
  }

  $("coachingTipText").textContent = analysis.coaching_tip || "Keep following structured verification.";

  // Transcript Timeline
  const timelineEl = $("transcriptTimeline");
  timelineEl.innerHTML = "";
  (analysis.transcript_turns || []).forEach((turn) => {
    const row = document.createElement("div");
    row.className = `turn-row ${escapeHtml(turn.speaker)}`;
    row.dataset.text = (turn.text || "").toLowerCase();
    row.innerHTML = `
      <div class="turn-meta">
        <strong>${escapeHtml(turn.speaker)}</strong>
        <span>${escapeHtml(turn.timestamp || "—")}</span>
      </div>
      <p class="turn-text">${escapeHtml(turn.text)}</p>
    `;
    timelineEl.appendChild(row);
  });
}

function highlightEvidenceInTranscript(quote) {
  const rows = Array.from(document.querySelectorAll("#transcriptTimeline .turn-row"));
  rows.forEach((r) => r.classList.remove("highlighted"));
  if (!quote) return;

  const cleanQuote = quote.toLowerCase().replace(/["']/g, "").trim();
  const snippet = cleanQuote.slice(0, 32);
  const match = rows.find(
    (r) => r.dataset.text.includes(cleanQuote) || (snippet.length > 8 && r.dataset.text.includes(snippet))
  );
  if (match) {
    match.classList.add("highlighted");
    match.scrollIntoView({ behavior: "smooth", block: "center" });
  }
}

// History
async function loadHistory() {
  try {
    const res = await fetch("/api/audits");
    const data = await res.json();
    const stats = data.stats || {};
    $("kpiTotal").textContent = String(stats.total_calls ?? 0);
    $("kpiAvg").textContent = stats.total_calls ? String(stats.avg_score) : "—";
    $("kpiHigh").textContent = String(stats.high_risk_calls ?? 0);
    $("kpiPromises").textContent = String(stats.promises_flagged ?? 0);

    state.historyItems = data.items || [];
    renderHistoryList();
  } catch {
    // Ignore transient fetch errors on startup
  }
}

function renderHistoryList() {
  const container = $("historyTableContainer");
  const filtered = state.historyItems.filter((item) =>
    state.historyFilter === "ALL" ? true : item.risk_level === state.historyFilter
  );

  if (filtered.length === 0) {
    container.innerHTML = `<p class="hint-text">No audited calls match this filter yet. Run an audit in Audit Studio!</p>`;
    return;
  }

  container.innerHTML = "";
  filtered.forEach((item) => {
    const row = document.createElement("div");
    row.className = "history-item";
    row.innerHTML = `
      <div class="history-main">
        <h4>${escapeHtml(item.source_name)}</h4>
        <p>${escapeHtml(item.department)} · ${escapeHtml(item.input_mode.toUpperCase())} · ${escapeHtml(item.call_summary)}</p>
      </div>
      <div class="history-right">
        <span class="mono-badge subtle">${item.risky_promises_count} flagged promises</span>
        <span class="risk-badge risk-${escapeHtml(item.risk_level)}">${item.compliance_score}/100 · ${escapeHtml(item.risk_level)}</span>
      </div>
    `;
    row.addEventListener("click", async () => {
      const res = await fetch(`/api/audits/${item.audit_id}`);
      const full = await res.json();
      renderReport(full);
      switchView("studio");
    });
    container.appendChild(row);
  });
}

// Rulebook Manager
function renderRulebook() {
  const deptKey = $("rulebookDeptSelect").value || Object.keys(state.rulesData)[0];
  const dept = state.rulesData[deptKey];
  const listEl = $("rulebookList");
  if (!dept) return;

  listEl.innerHTML = "";
  dept.rules.forEach((rule) => {
    const row = document.createElement("div");
    row.className = `rule-row ${rule.enabled ? "" : "disabled"}`;
    row.innerHTML = `
      <div>
        <h4>[${escapeHtml(rule.id)}] ${escapeHtml(rule.title)}</h4>
        <p>${escapeHtml(rule.description)}</p>
      </div>
      <div class="rule-actions">
        <span class="mono-badge subtle">-${rule.penalty} pts</span>
        <button class="btn-ghost-sm toggle-rule-btn" type="button">
          ${rule.enabled ? "Disable" : "Enable"}
        </button>
        <button class="btn-text-danger delete-rule-btn" type="button">Delete</button>
      </div>
    `;

    row.querySelector(".toggle-rule-btn").addEventListener("click", async () => {
      await fetch(`/api/rules/${deptKey}/${rule.id}/toggle`, { method: "PATCH" });
      await loadRules();
    });
    row.querySelector(".delete-rule-btn").addEventListener("click", async () => {
      await fetch(`/api/rules/${deptKey}/${rule.id}`, { method: "DELETE" });
      await loadRules();
    });

    listEl.appendChild(row);
  });
}

async function handleAddRule(e) {
  e.preventDefault();
  const deptKey = $("rulebookDeptSelect").value;
  const title = $("newRuleTitle").value.trim();
  const description = $("newRuleDesc").value.trim();
  const penalty = Number($("newRulePenalty").value || 15);
  if (!title || !description) return;

  await fetch(`/api/rules/${deptKey}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title, description, penalty }),
  });

  $("newRuleTitle").value = "";
  $("newRuleDesc").value = "";
  await loadRules();
}
