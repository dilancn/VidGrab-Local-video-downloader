/**
 * VidGrab Pro – Frontend Logic (v4 – Fixed)
 * ==========================================
 * Fixes: duplicate-ID bug (single shared options card),
 *        clip download, quality/format state, SSE progress,
 *        playlist batch, history drawer.
 */
"use strict";

// ─── Element refs (all unique – NO duplicate IDs) ─────────────────────────────
const urlInput           = document.getElementById("url-input");
const clearBtn           = document.getElementById("clear-btn");
const fetchBtn           = document.getElementById("fetch-btn");
const fetchSpinner       = document.getElementById("fetch-spinner");
const errorBanner        = document.getElementById("error-banner");
const errorText          = document.getElementById("error-text");

// Single-video info card (metadata only)
const infoCard           = document.getElementById("info-card");
const thumb              = document.getElementById("thumb");
const durationBadge      = document.getElementById("duration-badge");
const metaTitle          = document.getElementById("meta-title");
const metaUploader       = document.getElementById("meta-uploader");
const metaPlatform       = document.getElementById("meta-platform");

// Shared options card (used by both single + playlist)
const optionsCard        = document.getElementById("options-card");
const formatGroup        = document.getElementById("format-group");
const qualitySelect      = document.getElementById("quality-select");
const renderNote         = document.getElementById("render-note");
const rangeGroup         = document.getElementById("range-group");
const timeInputs         = document.getElementById("time-inputs");
const startTimeEl        = document.getElementById("start-time");
const endTimeEl          = document.getElementById("end-time");
const subCheckbox        = document.getElementById("sub-checkbox");
const subRow             = document.getElementById("sub-row");

// Download button (inside options card)
const downloadBtn        = document.getElementById("download-btn");
const downloadBtnText    = document.getElementById("download-btn-text");

// Progress card
const progressCard       = document.getElementById("progress-card");
const progressBarFill    = document.getElementById("progress-bar-fill");
const progressBarTrack   = document.getElementById("progress-bar-track");
const progressIcon       = document.getElementById("progress-icon");
const progressStatusText = document.getElementById("progress-status-text");
const statPercent        = document.getElementById("stat-percent");
const statSpeed          = document.getElementById("stat-speed");
const statEta            = document.getElementById("stat-eta");
const progressDone       = document.getElementById("progress-done");
const cancelDownloadBtn  = document.getElementById("cancel-download-btn");

// Playlist card
const playlistCard       = document.getElementById("playlist-card");
const playlistTitle      = document.getElementById("playlist-title");
const playlistCount      = document.getElementById("playlist-count");
const playlistList       = document.getElementById("playlist-list");
const selectAllBtn       = document.getElementById("select-all-btn");
const deselectAllBtn     = document.getElementById("deselect-all-btn");
const batchProgressList  = document.getElementById("batch-progress-list");

// History drawer
const historyBtn         = document.getElementById("history-btn");
const historyDrawer      = document.getElementById("history-drawer");
const historyClose       = document.getElementById("history-close");
const historyList        = document.getElementById("history-list");
const historyEmpty       = document.getElementById("history-empty");

// ─── App state ────────────────────────────────────────────────────────────────
let currentUrl            = "";
let currentClientId       = null;
let currentSSE            = null;
let currentQualities      = [];
let currentNativeHeights  = [];
let currentAudioFormats   = [];
let bestSizeStr           = "";
let isFetching            = false;
let isDownloading         = false;
let fetchController       = null;
let playlistEntries       = [];
let isPlaylistMode        = false;

// ─── Helpers ──────────────────────────────────────────────────────────────────
function fmtDuration(s) {
  if (!s || isNaN(s)) return "";
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = Math.floor(s % 60);
  return h > 0
    ? `${h}:${String(m).padStart(2,"0")}:${String(sec).padStart(2,"0")}`
    : `${m}:${String(sec).padStart(2,"0")}`;
}
function showError(msg) { errorText.textContent = msg; errorBanner.hidden = false; }
function hideError()    { errorBanner.hidden = true; }
function stopSSE()      { if (currentSSE) { currentSSE.close(); currentSSE = null; } }

function getFormat() {
  const checked = formatGroup.querySelector('input[name="format"]:checked');
  return checked ? checked.value : "mp4";
}
function getRange() {
  const checked = document.querySelector('input[name="range"]:checked');
  return checked ? checked.value : "full";
}
function getQualityObj() {
  const v = qualitySelect.value;
  if (v === "best") return null;
  return currentQualities.find(q => q.value === v) || null;
}

function escHtml(s) {
  return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}

// ─── Build format pills (dynamic, into the SINGLE format-group) ───────────────
function buildFormatPills(audioFormats) {
  formatGroup.innerHTML = "";

  const pills = [
    { value: "mp4",  icon: "🎬", label: "MP4" },
    { value: "mp3",  icon: "🎵", label: "MP3" },
  ];

  const seen = new Set(["mp4", "mp3"]);
  for (const af of audioFormats) {
    if (!seen.has(af.ext)) {
      seen.add(af.ext);
      pills.push({ value: af.ext, icon: "🎶", label: af.ext.toUpperCase() });
    }
  }

  pills.forEach(({ value, icon, label }) => {
    const lbl = document.createElement("label");
    lbl.className = "radio-pill";
    lbl.innerHTML = `
      <input type="radio" name="format" value="${value}" ${value === "mp4" ? "checked" : ""}>
      <span class="pill-inner">${icon} ${label}</span>`;
    lbl.querySelector("input").addEventListener("change", refreshQualityOptions);
    formatGroup.appendChild(lbl);
  });
}

// ─── Quality dropdown (populates the SINGLE quality-select) ──────────────────
function refreshQualityOptions() {
  const fmt = getFormat();
  qualitySelect.innerHTML = "";

  if (fmt === "mp3") {
    [
      { value: "320", label: "320 kbps (Best)" },
      { value: "192", label: "192 kbps" },
      { value: "128", label: "128 kbps" },
    ].forEach(({ value, label }) => addOpt(value, label));
    updateRenderNote(false);
    return;
  }

  // Other audio codecs (m4a, wav, flac, opus)
  if (fmt !== "mp4") {
    const nativeForFmt = currentAudioFormats.filter(af => af.ext === fmt);
    if (nativeForFmt.length) {
      nativeForFmt.forEach(af => addOpt(String(af.abr), af.label));
    } else {
      addOpt("best", "Best Available");
    }
    updateRenderNote(false);
    return;
  }

  // MP4 video qualities
  addOpt("best", "Best Available" + bestSizeStr);
  currentQualities.forEach(q => {
    const opt = addOpt(q.value, q.label);
    if (q.is_rendered) {
      opt.classList.add("opt-rendered");
      opt.dataset.rendered = "true";
    }
  });
  updateRenderNote(false);
}

function addOpt(value, label) {
  const opt = document.createElement("option");
  opt.value = value;
  opt.textContent = label;
  qualitySelect.appendChild(opt);
  return opt;
}

function updateRenderNote(show) {
  if (renderNote) renderNote.hidden = !show;
}

qualitySelect.addEventListener("change", () => {
  const q = getQualityObj();
  updateRenderNote(q ? !!q.is_rendered : false);
});

// ─── Range toggle ─────────────────────────────────────────────────────────────
document.querySelectorAll('input[name="range"]').forEach(r => {
  r.addEventListener("change", () => {
    const isCustom = getRange() === "custom";
    timeInputs.hidden = !isCustom;
    if (!isCustom) { startTimeEl.value = ""; endTimeEl.value = ""; }
  });
});

// ─── URL input events ─────────────────────────────────────────────────────────
urlInput.addEventListener("input", () => {
  clearBtn.hidden = !urlInput.value.trim();
  hideError();
});
urlInput.addEventListener("keydown", e => { if (e.key === "Enter") fetchBtn.click(); });

clearBtn.addEventListener("click", () => {
  if (isFetching && fetchController) { fetchController.abort(); fetchController = null; }
  stopSSE();
  urlInput.value  = "";
  clearBtn.hidden = true;
  hideError();
  infoCard.hidden     = true;
  playlistCard.hidden = true;
  optionsCard.hidden  = true;
  progressCard.hidden = true;
  currentUrl      = "";
  currentClientId = null;  // prevent stale cleanup timers from firing
  isPlaylistMode  = false;
  isDownloading   = false;
  setFetchIdle();
  urlInput.focus();
});

// ─── Fetch button ─────────────────────────────────────────────────────────────
function setFetchIdle() {
  isFetching = false;
  fetchBtn.innerHTML = '<span class="btn-icon">🔍</span><span>Fetch</span>';
  fetchBtn.classList.remove("btn-cancel-mode");
  fetchBtn.disabled   = false;
  fetchSpinner.hidden = true;
}
function setFetchLoading() {
  isFetching = true;
  fetchBtn.innerHTML = '<span class="btn-icon">✕</span><span>Cancel</span>';
  fetchBtn.classList.add("btn-cancel-mode");
  fetchBtn.disabled   = false;
  fetchSpinner.hidden = false;
}

fetchBtn.addEventListener("click", async () => {
  if (isFetching) {
    if (fetchController) { fetchController.abort(); fetchController = null; }
    setFetchIdle();
    return;
  }

  const url = urlInput.value.trim();
  if (!url) { showError("Please paste a video URL first."); return; }

  hideError();
  infoCard.hidden     = true;
  playlistCard.hidden = true;
  optionsCard.hidden  = true;
  progressCard.hidden = true;
  stopSSE();
  // Clear any stale client ID so old SSE callbacks can't fire triggerFileSave
  currentClientId = null;
  setFetchLoading();
  fetchController = new AbortController();

  try {
    const res  = await fetch("/api/video-info", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body:   JSON.stringify({ url }),
      signal: fetchController.signal,
    });
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);

    currentUrl = url;

    if (data.is_playlist) {
      // ── Playlist mode ──
      isPlaylistMode      = true;
      playlistEntries     = data.entries || [];
      currentQualities    = [];
      currentNativeHeights = [];
      currentAudioFormats = [];
      bestSizeStr         = "";

      playlistTitle.textContent = data.playlist_title || "Playlist";
      playlistCount.textContent = `${playlistEntries.length} video${playlistEntries.length !== 1 ? "s" : ""}`;
      buildPlaylistUI(playlistEntries);
      buildFormatPills([]);
      refreshQualityOptions();

      // Hide range (no clip for batch), hide subs (no per-video info)
      rangeGroup.hidden = true;
      subRow.hidden     = true;
      batchProgressList.hidden    = true;
      batchProgressList.innerHTML = "";

      // Change button text
      downloadBtnText.textContent = "Download Selected";
      downloadBtn.disabled = false;

      playlistCard.hidden = false;
      optionsCard.hidden  = false;

    } else {
      // ── Single video mode ──
      isPlaylistMode       = false;
      playlistEntries      = [];
      currentQualities     = data.qualities      || [];
      currentNativeHeights = data.native_heights  || [];
      currentAudioFormats  = data.audio_formats   || [];
      bestSizeStr          = data.best_size_str   || "";

      thumb.src = data.thumbnail || "";
      thumb.onerror = () => { thumb.src = ""; };
      metaTitle.textContent    = data.title    || "Unknown Title";
      metaUploader.textContent = "👤 " + (data.uploader || "Unknown");
      metaPlatform.textContent = data.platform || "";
      const dur = fmtDuration(data.duration);
      durationBadge.textContent = dur;
      durationBadge.hidden      = !dur;

      buildFormatPills(currentAudioFormats);
      refreshQualityOptions();

      // Reset range
      document.getElementById("radio-full").checked = true;
      timeInputs.hidden = true;
      startTimeEl.value = endTimeEl.value = "";
      rangeGroup.hidden = false;

      // Subtitle checkbox
      subRow.hidden = !data.has_subs;
      if (subCheckbox) subCheckbox.checked = false;

      // Batch progress hidden
      batchProgressList.hidden    = true;
      batchProgressList.innerHTML = "";

      // Button
      downloadBtnText.textContent = "Download";
      downloadBtn.disabled = false;

      infoCard.hidden    = false;
      optionsCard.hidden = false;
    }

  } catch (err) {
    if (err.name === "AbortError") return;
    showError(err.message || "Could not fetch video info.");
  } finally {
    fetchController = null;
    setFetchIdle();
  }
});

// ─── Playlist UI ──────────────────────────────────────────────────────────────
function buildPlaylistUI(entries) {
  playlistList.innerHTML = "";

  entries.forEach((entry, idx) => {
    const row = document.createElement("div");
    row.className  = "playlist-row";
    row.innerHTML = `
      <label class="pl-check-label">
        <input type="checkbox" class="pl-checkbox" checked data-idx="${idx}">
      </label>
      <img class="pl-thumb" src="${entry.thumbnail || ""}" alt=""
           onerror="this.src='';this.classList.add('pl-thumb-fallback')" loading="lazy">
      <div class="pl-info">
        <span class="pl-title">${escHtml(entry.title)}</span>
        <span class="pl-dur">${entry.duration ? fmtDuration(entry.duration) : ""}</span>
      </div>`;
    playlistList.appendChild(row);
  });
}

selectAllBtn.addEventListener("click", () => {
  playlistList.querySelectorAll(".pl-checkbox").forEach(cb => cb.checked = true);
});
deselectAllBtn.addEventListener("click", () => {
  playlistList.querySelectorAll(".pl-checkbox").forEach(cb => cb.checked = false);
});

// ─── Download button (handles BOTH single + batch) ───────────────────────────
downloadBtn.addEventListener("click", async () => {
  if (isDownloading) return;

  if (isPlaylistMode) {
    await startBatchDownload();
  } else {
    await startSingleDownload();
  }
});

// ─── Single download ─────────────────────────────────────────────────────────
async function startSingleDownload() {
  if (!currentUrl) return;

  const fmt        = getFormat();
  const quality    = qualitySelect.value;
  const rangeType  = getRange();
  const qObj       = (fmt === "mp4" && quality !== "best") ? getQualityObj() : null;
  const isRendered = qObj ? !!qObj.is_rendered : false;
  const startTime  = rangeType === "custom" ? startTimeEl.value.trim() : "";
  const endTime    = rangeType === "custom" ? endTimeEl.value.trim()   : "";

  if (rangeType === "custom" && (!startTime || !endTime)) {
    showError("Please enter both Start and End times for a custom clip.");
    return;
  }

  currentClientId = crypto.randomUUID();
  isDownloading   = true;

  hideError();
  stopSSE();
  resetProgressUI();
  progressCard.hidden      = false;
  cancelDownloadBtn.hidden = false;
  downloadBtn.disabled        = true;
  downloadBtnText.textContent = "Downloading…";

  try {
    const res = await fetch("/api/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url:            currentUrl,
        client_id:      currentClientId,
        format:         fmt,
        quality:        quality,
        is_rendered:    isRendered,
        native_heights: currentNativeHeights,
        range_type:     rangeType,
        start_time:     startTime,
        end_time:       endTime,
        download_subs:  subCheckbox ? subCheckbox.checked : false,
        title:          metaTitle.textContent,
        thumbnail:      thumb.src,
        platform:       metaPlatform.textContent,
        uploader:       metaUploader.textContent.replace("👤 ", ""),
      }),
    });
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
    startSSE(currentClientId);

  } catch (err) {
    showError(err.message || "Failed to start download.");
    progressCard.hidden      = true;
    cancelDownloadBtn.hidden = true;
    resetDownloadBtn();
  }
}

// ─── Batch download ──────────────────────────────────────────────────────────
async function startBatchDownload() {
  const checked = [...playlistList.querySelectorAll(".pl-checkbox:checked")];
  if (!checked.length) { showError("Select at least one video."); return; }

  isDownloading = true;
  downloadBtn.disabled        = true;
  downloadBtnText.textContent = "Downloading…";
  hideError();

  const selectedItems = checked.map(cb => {
    const idx   = parseInt(cb.dataset.idx);
    const entry = playlistEntries[idx];
    return { ...entry, client_id: crypto.randomUUID() };
  });

  const sharedOpts = {
    format:         getFormat(),
    quality:        qualitySelect.value,
    native_heights: currentNativeHeights,
    platform:       "",
    download_subs:  subCheckbox ? subCheckbox.checked : false,
  };

  // Build batch progress rows
  batchProgressList.innerHTML = "";
  selectedItems.forEach(item => {
    const row = document.createElement("div");
    row.className = "batch-row";
    row.innerHTML = `
      <div class="batch-row-header">
        <span class="batch-title">${escHtml(item.title)}</span>
        <span class="batch-status" id="bstat-${item.client_id}">Queued</span>
      </div>
      <div class="progress-bar-track small-track" role="progressbar">
        <div class="progress-bar-fill" id="bfill-${item.client_id}" style="width:0%"></div>
        <div class="progress-bar-shine"></div>
      </div>`;
    batchProgressList.appendChild(row);
  });
  batchProgressList.hidden = false;

  try {
    const res = await fetch("/api/batch-download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items: selectedItems, shared_options: sharedOpts }),
    });
    const data = await res.json();

    let completedCount = 0;
    const totalCount   = (data.items || []).length;

    // Subscribe SSE for each item
    (data.items || []).forEach(item => {
      const es = new EventSource(`/api/events?client_id=${encodeURIComponent(item.client_id)}`);
      es.onmessage = event => {
        const d    = JSON.parse(event.data);
        const fill   = document.getElementById(`bfill-${item.client_id}`);
        const status = document.getElementById(`bstat-${item.client_id}`);
        const pct    = Math.min(100, d.percent || 0);

        if (fill) fill.style.width = pct + "%";
        if (status) {
          const labels = {
            queued: "Queued", downloading: `${pct.toFixed(0)}%`,
            processing: "Processing…", rendering: "Rendering…",
            complete: "✅ Done", error: "❌ Error", cancelled: "⏹ Cancelled",
          };
          status.textContent = labels[d.status] || d.status;
          if (d.status === "complete")  status.style.color = "#4ade80";
          if (d.status === "error")   { status.style.color = "#f87171"; status.title = d.error || ""; }
        }

        if (["complete","error","cancelled"].includes(d.status)) {
          es.close();
          if (d.status === "complete") triggerFileSave(item.client_id);
          completedCount++;
          if (completedCount >= totalCount) {
            isDownloading = false;
            downloadBtn.disabled        = false;
            downloadBtnText.textContent = "Download Selected";
          }
        }
      };
      es.onerror = () => es.close();
    });

  } catch (err) {
    showError(err.message || "Batch download failed.");
    isDownloading = false;
    resetDownloadBtn();
  }
}

// ─── SSE for single download ─────────────────────────────────────────────────
function startSSE(clientId) {
  stopSSE();
  const es = new EventSource(`/api/events?client_id=${encodeURIComponent(clientId)}`);
  currentSSE = es;

  es.onmessage = event => {
    const d = JSON.parse(event.data);
    applyProgressUpdate(d);

    if (d.status === "complete") {
      stopSSE();
      progressBarFill.style.width    = "100%";
      statPercent.textContent        = "100%";
      progressIcon.textContent       = "✅";
      progressStatusText.textContent = "Complete!";
      progressDone.hidden            = false;
      cancelDownloadBtn.hidden       = true;
      triggerFileSave(clientId);
      isDownloading               = false;
      downloadBtn.disabled        = false;
      downloadBtnText.textContent = "Download Again";

    } else if (d.status === "cancelled") {
      stopSSE();
      progressIcon.textContent       = "⏹";
      progressStatusText.textContent = "Cancelled";
      cancelDownloadBtn.hidden       = true;
      isDownloading = false;
      resetDownloadBtn();

    } else if (d.status === "error") {
      stopSSE();
      showError("Download failed: " + (d.error || "Unknown error"));
      progressIcon.textContent       = "❌";
      progressStatusText.textContent = "Error";
      cancelDownloadBtn.hidden       = true;
      isDownloading = false;
      resetDownloadBtn();
    }
  };

  es.onerror = () => {
    console.warn("[SSE] connection dropped");
    stopSSE();
  };
}

// ─── Cancel download ─────────────────────────────────────────────────────────
cancelDownloadBtn.addEventListener("click", async () => {
  if (!currentClientId) return;
  stopSSE();
  try {
    await fetch("/api/cancel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body:   JSON.stringify({ client_id: currentClientId }),
    });
  } catch (_) {}
  progressIcon.textContent       = "⏹";
  progressStatusText.textContent = "Cancelled";
  cancelDownloadBtn.hidden       = true;
  isDownloading = false;
  resetDownloadBtn();
});

// ─── Progress display helpers ────────────────────────────────────────────────
const STATUS_DISPLAY = {
  downloading: ["⏬", "Downloading…"],
  starting:    ["⏳", "Preparing download…"],
  queued:      ["⏳", "Queued…"],
  processing:  ["⚙️", "Processing (merging / converting)…"],
  rendering:   ["🎨", "Rendering to requested resolution…"],
};

function applyProgressUpdate(d) {
  const pct = Math.min(100, Math.max(0, d.percent || 0));
  progressBarFill.style.width = pct + "%";
  progressBarTrack.setAttribute("aria-valuenow", pct);
  statPercent.textContent = pct.toFixed(1) + "%";
  statSpeed.textContent   = d.speed || "-- MB/s";
  statEta.textContent     = d.eta   ? "ETA " + d.eta : "ETA --";
  const entry = STATUS_DISPLAY[d.status];
  if (entry) {
    progressIcon.textContent       = entry[0];
    progressStatusText.textContent = entry[1];
  }
}

function resetProgressUI() {
  progressBarFill.style.width    = "0%";
  progressBarTrack.setAttribute("aria-valuenow", "0");
  statPercent.textContent        = "0%";
  statSpeed.textContent          = "-- MB/s";
  statEta.textContent            = "ETA --";
  progressIcon.textContent       = "⏳";
  progressStatusText.textContent = "Preparing download…";
  progressDone.hidden            = true;
}

function resetDownloadBtn() {
  downloadBtn.disabled        = false;
  downloadBtnText.textContent = isPlaylistMode ? "Download Selected" : "Download";
  isDownloading               = false;
}

// ─── File save trigger ────────────────────────────────────────────────────────
function triggerFileSave(clientId) {
  const a = document.createElement("a");
  a.href  = `/api/download-file?client_id=${encodeURIComponent(clientId)}`;
  a.style.display = "none";
  document.body.appendChild(a);

  // Small delay so the browser has registered the <a> before clicking
  setTimeout(() => {
    a.click();

    // Clean up the DOM element quickly, but delay the backend DELETE long enough
    // for the browser's download request to actually reach the server first.
    // Use 12 s so even slow connections complete the file transfer handshake.
    setTimeout(() => {
      try { document.body.removeChild(a); } catch (_) {}
    }, 500);

    setTimeout(() => {
      // Guard: only delete if no NEW download has taken over this client slot
      if (currentClientId !== clientId) {
        // Another download is running — don't touch it
        fetch(`/api/progress?client_id=${encodeURIComponent(clientId)}`, { method: "DELETE" })
          .catch(() => {});
        return;
      }
      // Same session is still the active one — safe to clean up
      fetch(`/api/progress?client_id=${encodeURIComponent(clientId)}`, { method: "DELETE" })
        .catch(() => {});
      // Reset currentClientId only if we're truly done and not downloading again
      if (!isDownloading) currentClientId = null;
    }, 12000);
  }, 100);
}

// ─── History drawer ───────────────────────────────────────────────────────────
historyBtn.addEventListener("click", () => {
  historyDrawer.classList.add("open");
  loadHistory();
});
historyClose.addEventListener("click", () => historyDrawer.classList.remove("open"));
historyDrawer.addEventListener("click", e => {
  if (e.target === historyDrawer) historyDrawer.classList.remove("open");
});

async function loadHistory() {
  historyList.innerHTML = '<div class="history-loading">Loading…</div>';
  historyEmpty.hidden   = true;
  try {
    const res   = await fetch("/api/history");
    const items = await res.json();
    historyList.innerHTML = "";
    if (Array.isArray(items) && items.length) {
      items.forEach(item => historyList.appendChild(buildHistoryRow(item)));
    } else {
      historyEmpty.hidden = false;
    }
  } catch (e) {
    historyList.innerHTML = '<p class="history-error">Failed to load history.</p>';
  }
}

function buildHistoryRow(item) {
  const div = document.createElement("div");
  div.className = "history-item";
  div.innerHTML = `
    <div class="hist-thumb-wrap">
      <img class="hist-thumb" src="${item.thumbnail || ""}" alt=""
           onerror="this.src='';this.classList.add('hist-thumb-fallback')" loading="lazy">
    </div>
    <div class="hist-info">
      <span class="hist-title">${escHtml(item.title || item.filename)}</span>
      <span class="hist-meta">${(item.format || "").toUpperCase()} · ${item.quality || ""} · ${item.size_str || ""}</span>
      <span class="hist-date">${item.date_str || ""}</span>
    </div>
    <div class="hist-actions">
      <button class="hist-play-btn" title="Preview">▶</button>
      <button class="hist-delete-btn" title="Delete">🗑</button>
    </div>`;

  div.querySelector(".hist-play-btn").addEventListener("click", () => {
    window.open(`/api/serve-file?name=${encodeURIComponent(item.filename)}`, "_blank");
  });
  div.querySelector(".hist-delete-btn").addEventListener("click", async () => {
    if (!confirm(`Delete "${item.filename}"?`)) return;
    const r = await fetch(`/api/history-file?name=${encodeURIComponent(item.filename)}`,
                          { method: "DELETE" });
    if (r.ok) {
      div.remove();
      if (!historyList.children.length) historyEmpty.hidden = false;
    } else {
      alert("Delete failed.");
    }
  });
  return div;
}
