/* KhmerDub Studio — Desktop Frontend Controller */

const state = {
  lang: "km",
  project: null,
  presets: {
    voice_presets: [],
    base_voices: [],
    audio_effects: [],
    video_color_presets: [],
  },
  selectedCharacterId: "char_1",
  selectedLineIds: new Set(),
  videoUrl: null,
  logoUrl: null,
  lastDubLinePlayed: null,
  busy: false,
  apiToken: null,
  linePage: 0,
  linePageSize: 60,
};

const els = {};

function $(id) {
  return document.getElementById(id);
}

function withToken(url, bustCache = false) {
  if (!url) return url;
  const sep = url.includes("?") ? "&" : "?";
  let out = url;
  if (state.apiToken && !url.includes("token=")) {
    out += `${sep}token=${encodeURIComponent(state.apiToken)}`;
  }
  if (bustCache) {
    out += `${out.includes("?") ? "&" : "?"}t=${Date.now()}`;
  }
  return out;
}

function fmtTime(sec) {
  const s = Math.max(0, Number(sec) || 0);
  const mins = Math.floor(s / 60);
  const rem = (s % 60).toFixed(1).padStart(4, "0");
  return `${String(mins).padStart(2, "0")}:${rem}`;
}

function setStatus(text, mode = "ready", progress = null) {
  els.statusText.textContent = text;
  els.statusIndicator.className = `status-dot ${mode}`;
  const pct = progress !== null && progress >= 0 ? Math.min(100, Math.max(0, progress)) : null;
  if (pct !== null) {
    els.progressWrap.classList.remove("hidden");
    els.progressFill.style.width = `${pct}%`;
    els.progressPct.textContent = `${Math.round(pct)}%`;
  } else {
    els.progressWrap.classList.add("hidden");
  }

  if (els.liveJobBanner) {
    if (mode === "busy") {
      els.liveJobBanner.classList.remove("hidden");
      els.liveJobMessage.textContent = text;
      const barPct = pct !== null ? pct : 15;
      els.liveJobBarFill.style.width = `${barPct}%`;
      els.liveJobPct.textContent = pct !== null ? `${Math.round(pct)}%` : "...";
    } else {
      els.liveJobBanner.classList.add("hidden");
    }
  }
}

function setBusy(isBusy) {
  state.busy = isBusy;
  [
    els.autoProcessBtn,
    els.translateAllBtn,
    els.synthesizeAllBtn,
    els.exportTopBtn,
    els.exportMainBtn,
    els.uploadVideoBtn,
  ].forEach((btn) => {
    if (btn) btn.disabled = isBusy;
  });
}

async function apiFetch(url, options = {}) {
  const headers = new Headers(options.headers || {});
  if (state.apiToken) {
    headers.set("X-KhmerDub-Token", state.apiToken);
  }
  return fetch(url, { ...options, headers });
}

async function apiJson(url, options = {}) {
  const res = await apiFetch(url, options);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      msg = data.detail || msg;
    } catch (_) {}
    throw new Error(msg);
  }
  return res.json();
}

async function pollJob(jobId, onProgress) {
  while (true) {
    const job = await apiJson(`/api/jobs/${jobId}`);
    if (onProgress) onProgress(job.progress || 0, job.message || "");
    if (job.status === "done") return job.result || {};
    if (job.status === "error") throw new Error(job.message || "Task failed");
    await new Promise((r) => setTimeout(r, 700));
  }
}

/* ---------------- Bilingual UI ---------------- */
function applyLanguage(lang) {
  state.lang = lang;
  const dict = window.KD_I18N[lang] || window.KD_I18N.km;
  document.documentElement.lang = lang;

  els.langKmBtn.classList.toggle("active", lang === "km");
  els.langEnBtn.classList.toggle("active", lang === "en");

  document.querySelectorAll("[data-i18n]").forEach((node) => {
    const key = node.getAttribute("data-i18n");
    if (dict[key]) node.textContent = dict[key];
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((node) => {
    const key = node.getAttribute("data-i18n-placeholder");
    if (dict[key]) node.placeholder = dict[key];
  });

  populatePresetDropdowns();
  renderVideoColorPresets();
  renderCharacters();
  renderLines();
  if (!state.project?.video_path) els.videoMetaText.textContent = dict.noVideoLoaded || "No video loaded";
  if (!state.project?.logo?.path) els.logoFileName.textContent = dict.noLogoSelected || "No logo selected";
}

function t(key) {
  const dict = window.KD_I18N[state.lang] || window.KD_I18N.km;
  return dict[key] || key;
}

/* ---------------- Presets & Characters ---------------- */
function populatePresetDropdowns() {
  if (!state.presets.voice_presets.length) return;

  els.charPresetSelect.innerHTML = "";
  for (const p of state.presets.voice_presets) {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = state.lang === "km" ? p.name_km : p.name_en;
    els.charPresetSelect.appendChild(opt);
  }

  els.charBaseVoiceSelect.innerHTML = "";
  for (const v of state.presets.base_voices) {
    const opt = document.createElement("option");
    opt.value = v.id;
    opt.textContent = state.lang === "km" ? v.name_km : v.name_en;
    els.charBaseVoiceSelect.appendChild(opt);
  }

  els.charEffectSelect.innerHTML = "";
  for (const fx of state.presets.audio_effects) {
    const opt = document.createElement("option");
    opt.value = fx.id;
    opt.textContent = state.lang === "km" ? fx.name_km : fx.name_en;
    els.charEffectSelect.appendChild(opt);
  }

  syncCharacterEditorFields();
}

function getSelectedCharacter() {
  if (!state.project) return null;
  return (
    state.project.characters.find((c) => c.id === state.selectedCharacterId) ||
    state.project.characters[0] ||
    null
  );
}

function renderCharacters() {
  if (!state.project) return;
  els.characterList.innerHTML = "";

  for (const ch of state.project.characters) {
    const item = document.createElement("div");
    item.className = `char-item ${ch.id === state.selectedCharacterId ? "active" : ""}`;
    item.onclick = () => {
      state.selectedCharacterId = ch.id;
      renderCharacters();
      syncCharacterEditorFields();
    };

    const main = document.createElement("div");
    main.className = "char-item-main";

    const dot = document.createElement("span");
    dot.className = "char-dot";
    dot.style.background = ch.color || "#E5A93B";

    const meta = document.createElement("div");
    meta.className = "char-meta";

    const name = document.createElement("div");
    name.className = "char-item-name";
    name.textContent = ch.name;

    const sub = document.createElement("div");
    sub.className = "char-item-sub";
    const voiceShort = ch.base_voice.includes("Sreymom") ? "Sreymom (F)" : "Piseth (M)";
    sub.textContent = `${voiceShort} · Pitch ${ch.pitch > 0 ? "+" : ""}${ch.pitch} · ${ch.speed.toFixed(2)}x`;

    meta.appendChild(name);
    meta.appendChild(sub);
    main.appendChild(dot);
    main.appendChild(meta);

    const actions = document.createElement("div");
    if (state.project.characters.length > 1) {
      const delBtn = document.createElement("button");
      delBtn.className = "btn btn-sm btn-danger-ghost";
      delBtn.textContent = "✕";
      delBtn.title = "Delete character";
      delBtn.onclick = (e) => {
        e.stopPropagation();
        deleteCharacter(ch.id);
      };
      actions.appendChild(delBtn);
    }

    item.appendChild(main);
    item.appendChild(actions);
    els.characterList.appendChild(item);
  }
}

function syncCharacterEditorFields() {
  const ch = getSelectedCharacter();
  if (!ch) return;
  els.charNameInput.value = ch.name;
  els.charPresetSelect.value = ch.preset_id || "hero_male";
  els.charBaseVoiceSelect.value = ch.base_voice;
  els.charPitchSlider.value = ch.pitch;
  els.charPitchVal.textContent = `${ch.pitch > 0 ? "+" : ""}${ch.pitch}`;
  els.charSpeedSlider.value = ch.speed;
  els.charSpeedVal.textContent = `${Number(ch.speed).toFixed(2)}x`;
  els.charVolumeSlider.value = ch.volume;
  els.charVolumeVal.textContent = `${Math.round(ch.volume * 100)}%`;
  els.charEffectSelect.value = ch.effect || "none";
}

function addCharacter() {
  if (!state.project) return;
  const idx = state.project.characters.length + 1;
  const palette = ["#E5A93B", "#EC4899", "#38BDF8", "#2EB872", "#F59E0B", "#14B8A6", "#FB923C"];
  const preset = state.presets.voice_presets[(idx - 1) % state.presets.voice_presets.length] || {};
  const newChar = {
    id: `char_${Date.now().toString(36)}`,
    name: state.lang === "km" ? `តួអង្គ ${idx}` : `Character ${idx}`,
    preset_id: preset.id || "hero_male",
    base_voice: preset.base_voice || "km-KH-PisethNeural",
    pitch: preset.pitch ?? 0.0,
    speed: preset.speed ?? 1.0,
    volume: 1.0,
    effect: preset.effect || "none",
    color: preset.color || palette[idx % palette.length],
  };
  state.project.characters.push(newChar);
  state.selectedCharacterId = newChar.id;
  renderCharacters();
  syncCharacterEditorFields();
  renderLines();
}

function deleteCharacter(charId) {
  if (!state.project || state.project.characters.length <= 1) return;
  state.project.characters = state.project.characters.filter((c) => c.id !== charId);
  const fallbackId = state.project.characters[0].id;
  for (const line of state.project.lines) {
    if (line.character_id === charId) line.character_id = fallbackId;
  }
  if (state.selectedCharacterId === charId) {
    state.selectedCharacterId = fallbackId;
  }
  renderCharacters();
  syncCharacterEditorFields();
  renderLines();
}

async function previewSelectedCharacterVoice() {
  const ch = getSelectedCharacter();
  if (!ch) return;
  try {
    setStatus(state.lang === "km" ? "កំពុងសាកល្បងសំឡេង..." : "Generating voice preview...", "busy");
    const sampleText =
      state.lang === "km"
        ? `សួស្តី! ខ្ញុំឈ្មោះ ${ch.name}។ នេះជាសំឡេងបញ្ចូលភាពយន្តខ្មែរ។`
        : "សួស្តី! នេះគឺជាសំឡេងសាកល្បងសម្រាប់បញ្ចូលសំឡេងភាពយន្តខ្មែរ។";
    const data = await apiJson("/api/voice/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text: sampleText,
        base_voice: ch.base_voice,
        pitch: ch.pitch,
        speed: ch.speed,
        effect: ch.effect,
      }),
    });
    els.previewAudioPlayer.src = withToken(data.audio_url, true);
    await els.previewAudioPlayer.play();
    setStatus(t("readyStatus"), "ready");
  } catch (err) {
    setStatus(err.message, "error");
  }
}

/* ---------------- Dialogue Lines & Timeline ---------------- */
function renderLines() {
  if (!state.project) return;
  const lines = state.project.lines;
  els.lineCountBadge.textContent = `${lines.length} ${state.lang === "km" ? "បន្ទាត់" : "lines"}`;
  els.linesContainer.innerHTML = "";

  if (!lines.length) {
    const empty = document.createElement("div");
    empty.className = "empty-lines";
    empty.textContent = t("emptyLinesHint");
    els.linesContainer.appendChild(empty);
    return;
  }

  const pageSize = state.linePageSize || 60;
  const totalPages = Math.max(1, Math.ceil(lines.length / pageSize));
  if (state.linePage >= totalPages) state.linePage = totalPages - 1;
  const startIdx = state.linePage * pageSize;
  const visibleSlice = lines.slice(startIdx, startIdx + pageSize);

  visibleSlice.forEach((line, sliceIdx) => {
    const index = startIdx + sliceIdx;
    const card = document.createElement("div");
    card.className = "line-card";
    card.dataset.lineId = line.id;

    // 1. Checkbox & Index
    const checkCol = document.createElement("div");
    checkCol.className = "line-check-col";
    const chk = document.createElement("input");
    chk.type = "checkbox";
    chk.checked = state.selectedLineIds.has(line.id);
    chk.onchange = () => {
      if (chk.checked) state.selectedLineIds.add(line.id);
      else state.selectedLineIds.delete(line.id);
    };
    const num = document.createElement("span");
    num.className = "line-num";
    num.textContent = `#${index + 1}`;
    checkCol.appendChild(chk);
    checkCol.appendChild(num);

    // 2. Time Start / End + Jump
    const timeCol = document.createElement("div");
    timeCol.className = "line-time-col";
    const pair = document.createElement("div");
    pair.className = "time-pair";

    const startIn = document.createElement("input");
    startIn.type = "number";
    startIn.step = "0.1";
    startIn.min = "0";
    startIn.className = "time-input";
    startIn.value = Number(line.start).toFixed(2);
    startIn.onchange = () => {
      line.start = Math.max(0, parseFloat(startIn.value) || 0);
      if (line.end <= line.start) line.end = Number((line.start + 1.0).toFixed(2));
      endIn.value = line.end.toFixed(2);
    };

    const endIn = document.createElement("input");
    endIn.type = "number";
    endIn.step = "0.1";
    endIn.min = "0.2";
    endIn.className = "time-input";
    endIn.value = Number(line.end).toFixed(2);
    endIn.onchange = () => {
      line.end = Math.max(line.start + 0.3, parseFloat(endIn.value) || line.start + 1);
    };

    pair.appendChild(startIn);
    pair.appendChild(endIn);

    const jumpBtn = document.createElement("button");
    jumpBtn.className = "btn btn-sm btn-ghost";
    jumpBtn.textContent = `⏱ ${fmtTime(line.start)}`;
    jumpBtn.onclick = () => {
      if (els.videoPlayer.src) {
        els.videoPlayer.currentTime = line.start;
      }
    };

    timeCol.appendChild(pair);
    timeCol.appendChild(jumpBtn);

    // 3. Character Selector + Audio Duration Pill
    const charCol = document.createElement("div");
    charCol.className = "line-char-col";

    const charSelect = document.createElement("select");
    charSelect.className = "char-select";
    for (const ch of state.project.characters) {
      const opt = document.createElement("option");
      opt.value = ch.id;
      opt.textContent = ch.name;
      charSelect.appendChild(opt);
    }
    charSelect.value = line.character_id;
    const activeChar = state.project.characters.find((c) => c.id === line.character_id);
    if (activeChar) {
      charSelect.style.borderLeft = `3px solid ${activeChar.color}`;
    }
    charSelect.onchange = () => {
      line.character_id = charSelect.value;
      const chosen = state.project.characters.find((c) => c.id === line.character_id);
      if (chosen) charSelect.style.borderLeft = `3px solid ${chosen.color}`;
    };

    const slot = Math.max(0.1, line.end - line.start);
    const pill = document.createElement("span");
    if (line.audio_duration) {
      const fits = line.audio_duration <= slot * 1.08;
      pill.className = `timing-pill ${fits ? "ready" : "warn"}`;
      pill.textContent = `${line.audio_duration.toFixed(1)}s / ${slot.toFixed(1)}s ${fits ? "✓" : "!"}`;
    } else {
      pill.className = "timing-pill";
      pill.textContent = `${t("slotLabel")} ${slot.toFixed(1)}s`;
    }

    charCol.appendChild(charSelect);
    charCol.appendChild(pill);

    // 4. Original + Khmer Text Inputs
    const textCol = document.createElement("div");
    textCol.className = "line-text-col";

    const origInput = document.createElement("input");
    origInput.type = "text";
    origInput.className = "line-orig-input";
    origInput.placeholder = t("origTextPlaceholder");
    origInput.value = line.original_text || "";
    origInput.oninput = () => {
      line.original_text = origInput.value;
    };

    const kmInput = document.createElement("textarea");
    kmInput.className = "line-khmer-input";
    kmInput.placeholder = t("khmerTextPlaceholder");
    kmInput.value = line.khmer_text || "";
    kmInput.oninput = () => {
      line.khmer_text = kmInput.value;
      line.custom_audio = false;
    };

    textCol.appendChild(origInput);
    textCol.appendChild(kmInput);

    // 5. Action Buttons
    const actCol = document.createElement("div");
    actCol.className = "line-actions-col";

    const playBtn = document.createElement("button");
    playBtn.className = "btn btn-sm btn-secondary icon-btn";
    playBtn.textContent = "▶";
    playBtn.title = "Play line voice";
    playBtn.onclick = () => playOrSynthesizeLine(line);

    const regenBtn = document.createElement("button");
    regenBtn.className = "btn btn-sm btn-primary icon-btn";
    regenBtn.innerHTML =
      '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/></svg>';
    regenBtn.title = "Generate / Regenerate Khmer voice";
    regenBtn.onclick = () => synthesizeSingleLine(line, true);

    const customBtn = document.createElement("button");
    customBtn.className = "btn btn-sm btn-ghost icon-btn";
    customBtn.textContent = "📁";
    customBtn.title = "Upload custom recorded voice for this line";
    const hiddenAudioIn = document.createElement("input");
    hiddenAudioIn.type = "file";
    hiddenAudioIn.accept = "audio/*";
    hiddenAudioIn.hidden = true;
    hiddenAudioIn.onchange = async () => {
      if (hiddenAudioIn.files && hiddenAudioIn.files[0]) {
        await uploadCustomAudioForLine(line, hiddenAudioIn.files[0]);
      }
    };
    customBtn.onclick = () => hiddenAudioIn.click();

    const delBtn = document.createElement("button");
    delBtn.className = "btn btn-sm btn-danger-ghost icon-btn";
    delBtn.textContent = "✕";
    delBtn.title = "Delete line";
    delBtn.onclick = () => {
      state.project.lines = state.project.lines.filter((l) => l.id !== line.id);
      state.selectedLineIds.delete(line.id);
      renderLines();
    };

    actCol.appendChild(playBtn);
    actCol.appendChild(regenBtn);
    actCol.appendChild(customBtn);
    actCol.appendChild(delBtn);
    actCol.appendChild(hiddenAudioIn);

    card.appendChild(checkCol);
    card.appendChild(timeCol);
    card.appendChild(charCol);
    card.appendChild(textCol);
    card.appendChild(actCol);
    els.linesContainer.appendChild(card);
  });

  if (totalPages > 1) {
    const pager = document.createElement("div");
    pager.style.display = "flex";
    pager.style.justifyContent = "center";
    pager.style.alignItems = "center";
    pager.style.gap = "10px";
    pager.style.padding = "8px 0";

    const prevBtn = document.createElement("button");
    prevBtn.className = "btn btn-sm btn-secondary";
    prevBtn.textContent = "◀";
    prevBtn.disabled = state.linePage === 0;
    prevBtn.onclick = () => {
      state.linePage = Math.max(0, state.linePage - 1);
      renderLines();
    };

    const label = document.createElement("span");
    label.className = "hint-text";
    label.textContent = `Page ${state.linePage + 1} / ${totalPages} (${startIdx + 1}-${Math.min(lines.length, startIdx + pageSize)})`;

    const nextBtn = document.createElement("button");
    nextBtn.className = "btn btn-sm btn-secondary";
    nextBtn.textContent = "▶";
    nextBtn.disabled = state.linePage >= totalPages - 1;
    nextBtn.onclick = () => {
      state.linePage = Math.min(totalPages - 1, state.linePage + 1);
      renderLines();
    };

    pager.appendChild(prevBtn);
    pager.appendChild(label);
    pager.appendChild(nextBtn);
    els.linesContainer.appendChild(pager);
  }
}

async function synthesizeSingleLine(line, playAfter = false) {
  if (!state.project) return;
  const ch =
    state.project.characters.find((c) => c.id === line.character_id) ||
    state.project.characters[0];
  try {
    setStatus(state.lang === "km" ? "កំពុងបង្កើតសំឡេង..." : "Synthesizing line...", "busy");
    const res = await apiJson("/api/synthesize-line", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: state.project.project_id,
        line,
        character: ch,
        auto_fit_timing: state.project.audio_mix.auto_fit_timing,
      }),
    });
    line.audio_path = res.audio_path;
    line.audio_url = withToken(res.audio_url);
    line.audio_duration = res.audio_duration;
    line.status = "ready";
    renderLines();
    setStatus(t("readyStatus"), "ready");
    if (playAfter && res.audio_url) {
      els.previewAudioPlayer.src = withToken(res.audio_url, true);
      await els.previewAudioPlayer.play();
    }
  } catch (err) {
    setStatus(err.message, "error");
  }
}

async function playOrSynthesizeLine(line) {
  if (line.audio_url) {
    els.previewAudioPlayer.src = withToken(line.audio_url, true);
    await els.previewAudioPlayer.play();
  } else {
    await synthesizeSingleLine(line, true);
  }
}

async function uploadCustomAudioForLine(line, file) {
  if (!state.project) return;
  const ch =
    state.project.characters.find((c) => c.id === line.character_id) ||
    state.project.characters[0];
  const fd = new FormData();
  fd.append("file", file);
  fd.append("pitch", "0");
  fd.append("speed", "1.0");
  fd.append("volume", String(ch.volume || 1.0));
  fd.append("effect", ch.effect || "none");

  try {
    setStatus("Uploading custom audio...", "busy");
    const res = await apiJson(
      `/api/projects/${state.project.project_id}/lines/${line.id}/upload-audio`,
      { method: "POST", body: fd }
    );
    line.audio_path = res.audio_path;
    line.audio_url = withToken(res.audio_url);
    line.audio_duration = res.audio_duration;
    line.custom_audio = true;
    line.status = "ready";
    renderLines();
    setStatus(t("readyStatus"), "ready");
  } catch (err) {
    setStatus(err.message, "error");
  }
}

function addManualLine() {
  if (!state.project) return;
  const lines = state.project.lines;
  const lastEnd = lines.length ? lines[lines.length - 1].end : els.videoPlayer.currentTime || 0;
  const start = Number(lastEnd.toFixed(2));
  const end = Number((start + 2.5).toFixed(2));
  lines.push({
    id: `line_${Date.now().toString(36)}`,
    start,
    end,
    original_text: "",
    khmer_text: "",
    character_id: state.selectedCharacterId || state.project.characters[0].id,
    audio_path: null,
    audio_duration: null,
    custom_audio: false,
    status: "pending",
  });
  state.linePage = Math.max(0, Math.ceil(lines.length / (state.linePageSize || 60)) - 1);
  renderLines();
  els.linesContainer.scrollTop = els.linesContainer.scrollHeight;
}

/* ---------------- Video Loading & Live Preview ---------------- */
async function handleVideoUpload(file) {
  if (!file || !state.project) return;
  const fd = new FormData();
  fd.append("file", file);
  try {
    setStatus(state.lang === "km" ? "កំពុងផ្ទុកវីដេអូ..." : "Uploading video...", "busy", 30);
    const meta = await apiJson(`/api/projects/${state.project.project_id}/upload-video`, {
      method: "POST",
      body: fd,
    });
    applyLoadedVideoMeta(meta);
    await saveCurrentProject();
    setStatus(t("readyStatus"), "ready");
  } catch (err) {
    setStatus(err.message, "error");
  }
}

function applyLoadedVideoMeta(meta) {
  state.project.video_path = meta.video_path;
  state.project.video_duration = meta.duration;
  state.project.video_width = meta.width;
  state.project.video_height = meta.height;
  state.project.video_has_audio = meta.has_audio;
  state.videoUrl = withToken(meta.video_url, true);

  els.videoPlayer.src = state.videoUrl;
  els.videoPlaceholder.classList.add("hidden");
  els.seekBar.max = String(meta.duration || 100);
  els.videoMetaText.textContent = `${meta.filename || "Video"} · ${meta.width}x${meta.height} · ${fmtTime(meta.duration)}`;
  updateLivePreviewOverlays();
}

function updateLivePreviewOverlays() {
  if (!state.project) return;
  const fx = state.project.effects;
  const logo = state.project.logo;

  // CSS filter preview on <video>
  const b = 1 + (fx.brightness || 0);
  const c = fx.contrast || 1;
  const s = fx.saturation ?? 1;
  const w = fx.warmth || 0;
  const sepia = w > 0 ? Math.min(0.45, w * 1.1) : 0;
  const hue = w < 0 ? Math.round(w * 60) : 0;

  els.videoPlayer.style.filter = `brightness(${b}) contrast(${c}) saturate(${s}) sepia(${sepia}) hue-rotate(${hue}deg)`;
  els.videoPlayer.style.transform = fx.flip_horizontal ? "scaleX(-1)" : "none";
  els.vignettePreview.classList.toggle("hidden", !fx.vignette);

  // Logo overlay preview
  if (logo.enabled && state.logoUrl) {
    els.logoOverlayPreview.src = state.logoUrl;
    els.logoOverlayPreview.classList.remove("hidden");
    els.logoOverlayPreview.style.width = `${logo.scale_percent}%`;
    els.logoOverlayPreview.style.opacity = String(logo.opacity);

    const m = `${Math.round(logo.margin_px * 0.45)}px`;
    els.logoOverlayPreview.style.top = "";
    els.logoOverlayPreview.style.bottom = "";
    els.logoOverlayPreview.style.left = "";
    els.logoOverlayPreview.style.right = "";
    els.logoOverlayPreview.style.transform = "";

    if (logo.position === "top-left") {
      els.logoOverlayPreview.style.top = m;
      els.logoOverlayPreview.style.left = m;
    } else if (logo.position === "top-right") {
      els.logoOverlayPreview.style.top = m;
      els.logoOverlayPreview.style.right = m;
    } else if (logo.position === "bottom-left") {
      els.logoOverlayPreview.style.bottom = m;
      els.logoOverlayPreview.style.left = m;
    } else if (logo.position === "bottom-right") {
      els.logoOverlayPreview.style.bottom = m;
      els.logoOverlayPreview.style.right = m;
    } else {
      els.logoOverlayPreview.style.top = "50%";
      els.logoOverlayPreview.style.left = "50%";
      els.logoOverlayPreview.style.transform = "translate(-50%, -50%)";
    }
  } else {
    els.logoOverlayPreview.classList.add("hidden");
  }
}

function renderVideoColorPresets() {
  if (!state.project) return;
  els.videoPresetGrid.innerHTML = "";
  for (const p of state.presets.video_color_presets) {
    const btn = document.createElement("button");
    btn.className = `preset-chip ${state.project.effects.preset === p.id ? "active" : ""}`;
    btn.textContent = state.lang === "km" ? p.name_km : p.name_en;
    btn.onclick = () => {
      const fx = state.project.effects;
      fx.preset = p.id;
      fx.brightness = p.brightness;
      fx.contrast = p.contrast;
      fx.saturation = p.saturation;
      fx.warmth = p.warmth;
      fx.vignette = p.vignette;
      syncEffectsControls();
      renderVideoColorPresets();
      updateLivePreviewOverlays();
    };
    els.videoPresetGrid.appendChild(btn);
  }
}

function syncEffectsControls() {
  const fx = state.project.effects;
  if (els.aspectRatioGrid) {
    const ar = fx.aspect_ratio || "original";
    els.aspectRatioGrid.querySelectorAll("[data-aspect]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.aspect === ar);
    });
  }
  els.fxBrightnessSlider.value = fx.brightness;
  els.fxBrightnessVal.textContent = Number(fx.brightness).toFixed(2);
  els.fxContrastSlider.value = fx.contrast;
  els.fxContrastVal.textContent = Number(fx.contrast).toFixed(2);
  els.fxSaturationSlider.value = fx.saturation;
  els.fxSaturationVal.textContent = Number(fx.saturation).toFixed(2);
  els.fxWarmthSlider.value = fx.warmth;
  els.fxWarmthVal.textContent = Number(fx.warmth).toFixed(2);
  els.fxVignetteToggle.checked = !!fx.vignette;
  els.fxFlipToggle.checked = !!fx.flip_horizontal;
  els.fxFadeInInput.value = fx.fade_in;
  els.fxFadeOutInput.value = fx.fade_out;
  els.burnSubsToggle.checked = !!fx.burn_subtitles;
  els.subFontSizeInput.value = fx.subtitle_font_size;
  els.subMarginVInput.value = fx.subtitle_margin_v;
}

/* ---------------- Auto-Pipeline & Batch Actions ---------------- */
async function runAutoTranscribeAndTranslate() {
  if (!state.project || !state.project.video_path) {
    setStatus(state.lang === "km" ? "សូមជ្រើសរើសវីដេអូជាមុនសិន!" : "Please load a video first!", "error");
    return;
  }
  if (state.busy) return;
  setBusy(true);
  await saveCurrentProject();
  try {
    setStatus(
      state.lang === "km"
        ? "កំពុងដំណើរការ 1-Click Auto Dub (បំបែកសំឡេង → បកប្រែខ្មែរ → បង្កើតសំឡេង)..."
        : "Running 1-Click Auto Dub (Transcribe → Translate → Khmer Voices)...",
      "busy",
      5
    );
    const { job_id } = await apiJson("/api/transcribe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: state.project.project_id,
        model_size: els.whisperModelSelect.value,
        source_lang: els.sourceLangSelect.value,
        auto_translate: true,
        auto_synthesize: true,
      }),
    });
    const result = await pollJob(job_id, (pct, msg) => setStatus(msg, "busy", pct));
    state.project.lines = (result.lines || []).map((l) => {
      if (l.audio_path) {
        const fname = l.audio_path.split(/[\\/]/).pop();
        l.audio_url = withToken(`/api/files/${state.project.project_id}/audio/${fname}`);
      }
      return l;
    });
    state.selectedLineIds.clear();
    state.linePage = 0;
    renderLines();
    await saveCurrentProject();
    setStatus(
      state.lang === "km"
        ? `រួចរាល់! បង្កើតសំឡេងខ្មែរ ${state.project.lines.length} បន្ទាត់ — ចុច ▶ ដើម្បីស្តាប់ ឬ ⬇ ដើម្បីនាំចេញ MP4`
        : `Done! Dubbed ${state.project.lines.length} lines — press ▶ to preview or Export MP4`,
      "ready"
    );
  } catch (err) {
    setStatus(err.message, "error");
  } finally {
    setBusy(false);
  }
}

async function translateAllLines() {
  if (!state.project || !state.project.lines.length || state.busy) return;
  setBusy(true);
  try {
    setStatus(state.lang === "km" ? "កំពុងបកប្រែជាភាសាខ្មែរ..." : "Translating to Khmer...", "busy", 45);
    const res = await apiJson(`/api/translate-batch?source_lang=${encodeURIComponent(els.sourceLangSelect.value)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(state.project.lines),
    });
    state.project.lines = res.lines || state.project.lines;
    renderLines();
    await saveCurrentProject();
    setStatus(t("readyStatus"), "ready");
  } catch (err) {
    setStatus(err.message, "error");
  } finally {
    setBusy(false);
  }
}

async function generateAllVoices() {
  if (!state.project || !state.project.lines.length || state.busy) return;
  setBusy(true);
  try {
    setStatus(state.lang === "km" ? "កំពុងបង្កើតសំឡេងតួអង្គ..." : "Generating all Khmer voices...", "busy", 5);
    const { job_id } = await apiJson("/api/synthesize-all", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: state.project.project_id,
        characters: state.project.characters,
        lines: state.project.lines,
        auto_fit_timing: state.project.audio_mix.auto_fit_timing,
      }),
    });
    const result = await pollJob(job_id, (pct, msg) => setStatus(msg, "busy", pct));
    if (result.lines) {
      state.project.lines = result.lines.map((l) => {
        if (l.audio_path) {
          const fname = l.audio_path.split(/[\\/]/).pop();
          l.audio_url = withToken(`/api/files/${state.project.project_id}/audio/${fname}`);
        }
        return l;
      });
    }
    renderLines();
    await saveCurrentProject();
    setStatus(state.lang === "km" ? "បានបង្កើតសំឡេងរួចរាល់!" : "All Khmer voices ready!", "ready");
  } catch (err) {
    setStatus(err.message, "error");
  } finally {
    setBusy(false);
  }
}

async function exportFinalVideo() {
  if (!state.project || !state.project.video_path) {
    setStatus(state.lang === "km" ? "សូមជ្រើសរើសវីដេអូជាមុនសិន!" : "Load a video first!", "error");
    return;
  }
  if (state.busy) return;
  setBusy(true);
  await saveCurrentProject();
  els.exportResultBox.classList.add("hidden");

  try {
    setStatus(state.lang === "km" ? "កំពុងផលិតវីដេអូ MP4..." : "Rendering MP4...", "busy", 5);
    const { job_id } = await apiJson("/api/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: state.project.project_id,
        output_filename: els.outputFilenameInput.value.trim() || "khmer_dubbed_movie.mp4",
        characters: state.project.characters,
        lines: state.project.lines,
        logo: state.project.logo,
        effects: state.project.effects,
        audio_mix: state.project.audio_mix,
      }),
    });
    const res = await pollJob(job_id, (pct, msg) => setStatus(msg, "busy", pct));
    els.exportResultBox.classList.remove("hidden");
    els.downloadExportLink.href = withToken(res.download_url);
    els.downloadExportLink.download = res.filename || "khmer_dubbed_movie.mp4";
    els.exportLocalPathText.textContent = res.local_path || "";

    if (window.khmerDubDesktop && res.local_path) {
      els.revealFolderBtn.classList.remove("hidden");
      els.revealFolderBtn.onclick = () => window.khmerDubDesktop.revealFile(res.local_path);
    }
    setStatus(t("exportReady"), "ready");
  } catch (err) {
    setStatus(err.message, "error");
  } finally {
    setBusy(false);
  }
}

/* ---------------- Project Persistence ---------------- */
async function createNewProject() {
  const proj = await apiJson("/api/projects/new", { method: "POST" });
  loadProjectIntoState(proj);
}

function loadProjectIntoState(proj) {
  state.project = proj;
  state.selectedCharacterId = proj.characters?.[0]?.id || "char_1";
  state.selectedLineIds.clear();
  state.linePage = 0;
  els.projectNameInput.value = proj.name || "Untitled Khmer Dub";

  // Rebuild URLs for existing video/logo/audio
  if (proj.video_path) {
    const vname = proj.video_path.split(/[\\/]/).pop();
    state.videoUrl = withToken(`/api/files/${proj.project_id}/video/${vname}`);
    els.videoPlayer.src = state.videoUrl;
    els.videoPlaceholder.classList.add("hidden");
    els.seekBar.max = String(proj.video_duration || 100);
    els.videoMetaText.textContent = `${vname} · ${proj.video_width}x${proj.video_height} · ${fmtTime(proj.video_duration)}`;
  } else {
    state.videoUrl = null;
    els.videoPlayer.removeAttribute("src");
    els.videoPlaceholder.classList.remove("hidden");
    els.videoMetaText.textContent = t("noVideoLoaded");
  }

  if (proj.logo?.path) {
    const lname = proj.logo.path.split(/[\\/]/).pop();
    state.logoUrl = withToken(`/api/files/${proj.project_id}/asset/${lname}`);
    els.logoFileName.textContent = lname;
  } else {
    state.logoUrl = null;
    els.logoFileName.textContent = t("noLogoSelected");
  }

  for (const l of proj.lines || []) {
    if (l.audio_path && !l.audio_url) {
      const aname = l.audio_path.split(/[\\/]/).pop();
      l.audio_url = withToken(`/api/files/${proj.project_id}/audio/${aname}`);
    }
  }

  // Sync Logo & Audio Mix controls
  els.logoEnabledToggle.checked = !!proj.logo.enabled;
  els.logoSizeSlider.value = proj.logo.scale_percent;
  els.logoSizeVal.textContent = `${proj.logo.scale_percent}%`;
  els.logoOpacitySlider.value = proj.logo.opacity;
  els.logoOpacityVal.textContent = `${Math.round(proj.logo.opacity * 100)}%`;
  els.logoMarginSlider.value = proj.logo.margin_px;
  els.logoMarginVal.textContent = `${proj.logo.margin_px}px`;
  document.querySelectorAll("#logoPosGrid .pos-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.pos === proj.logo.position);
  });

  els.origVolSlider.value = proj.audio_mix.original_volume;
  els.origVolVal.textContent = `${Math.round(proj.audio_mix.original_volume * 100)}%`;
  els.dubVolSlider.value = proj.audio_mix.dub_volume;
  els.dubVolVal.textContent = `${Math.round(proj.audio_mix.dub_volume * 100)}%`;
  els.autoDuckToggle.checked = !!proj.audio_mix.auto_duck;
  els.autoFitToggle.checked = !!proj.audio_mix.auto_fit_timing;

  syncEffectsControls();
  renderVideoColorPresets();
  renderCharacters();
  syncCharacterEditorFields();
  renderLines();
  updateLivePreviewOverlays();
}

async function saveCurrentProject() {
  if (!state.project) return;
  state.project.name = els.projectNameInput.value.trim() || "Untitled Khmer Dub";
  await apiJson(`/api/projects/${state.project.project_id}/save`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(state.project),
  });
}

/* ---------------- Video Playback & Live Dub Sync ---------------- */
function onVideoTimeUpdate() {
  const tCur = els.videoPlayer.currentTime || 0;
  const dur = els.videoPlayer.duration || state.project?.video_duration || 0;
  els.seekBar.value = String(tCur);
  els.timecodeDisplay.textContent = `${fmtTime(tCur)} / ${fmtTime(dur)}`;

  if (!state.project) return;
  const activeLine = state.project.lines.find((l) => tCur >= l.start && tCur <= l.end);

  // Live Khmer subtitle overlay
  if (activeLine && (activeLine.khmer_text || activeLine.original_text)) {
    els.subtitleOverlayPreview.textContent = activeLine.khmer_text || activeLine.original_text;
    els.subtitleOverlayPreview.classList.remove("hidden");
  } else {
    els.subtitleOverlayPreview.classList.add("hidden");
  }

  // Highlight active cue card
  document.querySelectorAll(".line-card.active-playback").forEach((el) => {
    if (!activeLine || el.dataset.lineId !== activeLine.id) {
      el.classList.remove("active-playback");
    }
  });
  if (activeLine) {
    const row = document.querySelector(`.line-card[data-line-id="${activeLine.id}"]`);
    if (row) row.classList.add("active-playback");
  }

  // Synced Dub Preview Audio
  if (!els.videoPlayer.paused && els.previewDubAudioToggle.checked) {
    if (activeLine && activeLine.audio_url) {
      if (state.lastDubLinePlayed !== activeLine.id) {
        state.lastDubLinePlayed = activeLine.id;
        els.previewAudioPlayer.src = activeLine.audio_url;
        els.previewAudioPlayer.volume = Math.min(1.0, state.project.audio_mix.dub_volume || 1.0);
        els.previewAudioPlayer.play().catch(() => {});
      }
      // Duck video element volume live
      const origV = state.project.audio_mix.original_volume ?? 0.22;
      els.videoPlayer.volume = state.project.audio_mix.auto_duck ? Math.min(1, origV * 0.35) : Math.min(1, origV);
    } else {
      state.lastDubLinePlayed = null;
      els.videoPlayer.volume = Math.min(1, state.project.audio_mix.original_volume ?? 0.22);
    }
  }
}

/* ---------------- Initialization & Event Wiring ---------------- */
function cacheElements() {
  [
    "projectNameInput", "saveProjectBtn", "projectsModalBtn", "uploadVideoBtn", "videoFileInput",
    "whisperModelSelect", "sourceLangSelect", "autoProcessBtn", "exportTopBtn", "langKmBtn", "langEnBtn",
    "characterList", "addCharacterBtn", "charNameInput", "charPresetSelect", "charBaseVoiceSelect",
    "charPitchSlider", "charPitchVal", "charSpeedSlider", "charSpeedVal", "charVolumeSlider",
    "charVolumeVal", "charEffectSelect", "previewCharVoiceBtn", "bulkAssignCharBtn", "videoStage",
    "videoPlayer", "videoPlaceholder", "placeholderUploadBtn", "logoOverlayPreview", "vignettePreview",
    "subtitleOverlayPreview", "playPauseBtn", "timecodeDisplay", "seekBar", "previewDubAudioToggle",
    "addLineBtn", "importSrtBtn", "srtFileInput", "exportSrtBtn", "autoAssignSpeakersBtn",
    "translateAllBtn", "synthesizeAllBtn", "selectAllLinesChk", "findInput", "replaceInput",
    "replaceAllBtn", "lineCountBadge", "linesContainer", "logoEnabledToggle", "uploadLogoBtn",
    "logoFileInput", "logoFileName", "logoPosGrid", "logoSizeSlider", "logoSizeVal",
    "logoOpacitySlider", "logoOpacityVal", "logoMarginSlider", "logoMarginVal", "videoPresetGrid",
    "fxBrightnessSlider", "fxBrightnessVal", "fxContrastSlider", "fxContrastVal",
    "fxSaturationSlider", "fxSaturationVal", "fxWarmthSlider", "fxWarmthVal", "fxVignetteToggle",
    "fxFlipToggle", "fxFadeInInput", "fxFadeOutInput", "burnSubsToggle", "subFontSizeInput",
    "subMarginVInput", "origVolSlider", "origVolVal", "dubVolSlider", "dubVolVal", "autoDuckToggle",
    "autoFitToggle", "outputFilenameInput", "exportMainBtn", "exportResultBox",
    "exportLocalPathText", "downloadExportLink", "revealFolderBtn", "statusIndicator", "statusText",
    "progressWrap", "progressFill", "progressPct", "videoMetaText", "projectsModal",
    "closeProjectsModalBtn", "projectsList", "newProjectModalBtn", "previewAudioPlayer",
    "liveJobBanner", "liveJobMessage", "liveJobPct", "liveJobBarFill", "aspectRatioGrid",
  ].forEach((id) => {
    els[id] = $(id);
  });
}

function wireEvents() {
  els.langKmBtn.onclick = () => applyLanguage("km");
  els.langEnBtn.onclick = () => applyLanguage("en");

  // Tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.onclick = () => {
      const target = btn.dataset.tab;
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${target}`));
    };
  });

  // Video loading (Desktop native dialog if Electron, else file input)
  const triggerVideoPick = async () => {
    if (window.khmerDubDesktop?.pickVideoFile) {
      const chosen = await window.khmerDubDesktop.pickVideoFile();
      if (chosen && state.project) {
        const fd = new FormData();
        fd.append("local_path", chosen);
        setStatus("Loading local video...", "busy", 40);
        const meta = await apiJson(`/api/projects/${state.project.project_id}/load-local-video`, {
          method: "POST",
          body: fd,
        });
        applyLoadedVideoMeta(meta);
        await saveCurrentProject();
        setStatus(t("readyStatus"), "ready");
        return;
      }
    }
    els.videoFileInput.click();
  };
  els.uploadVideoBtn.onclick = triggerVideoPick;
  els.placeholderUploadBtn.onclick = triggerVideoPick;
  els.videoFileInput.onchange = () => {
    if (els.videoFileInput.files?.[0]) handleVideoUpload(els.videoFileInput.files[0]);
  };

  // Drag & drop video
  els.videoStage.addEventListener("dragover", (e) => e.preventDefault());
  els.videoStage.addEventListener("drop", (e) => {
    e.preventDefault();
    const f = e.dataTransfer?.files?.[0];
    if (f) handleVideoUpload(f);
  });

  // Video transport
  els.playPauseBtn.onclick = () => {
    if (!els.videoPlayer.src) return;
    if (els.videoPlayer.paused) {
      els.videoPlayer.play();
      els.playPauseBtn.textContent = `⏸ ${t("pause")}`;
    } else {
      els.videoPlayer.pause();
      els.previewAudioPlayer.pause();
      els.playPauseBtn.textContent = `▶ ${t("play")}`;
    }
  };
  els.videoPlayer.addEventListener("ended", () => {
    els.playPauseBtn.textContent = `▶ ${t("play")}`;
  });
  els.videoPlayer.addEventListener("timeupdate", onVideoTimeUpdate);
  els.seekBar.oninput = () => {
    els.videoPlayer.currentTime = parseFloat(els.seekBar.value) || 0;
    state.lastDubLinePlayed = null;
  };

  // Character Editor
  els.addCharacterBtn.onclick = addCharacter;
  els.charNameInput.oninput = () => {
    const ch = getSelectedCharacter();
    if (ch) {
      ch.name = els.charNameInput.value;
      renderCharacters();
      renderLines();
    }
  };
  els.charPresetSelect.onchange = () => {
    const ch = getSelectedCharacter();
    const preset = state.presets.voice_presets.find((p) => p.id === els.charPresetSelect.value);
    if (ch && preset) {
      ch.preset_id = preset.id;
      ch.base_voice = preset.base_voice;
      ch.pitch = preset.pitch;
      ch.speed = preset.speed;
      ch.effect = preset.effect;
      ch.color = preset.color;
      syncCharacterEditorFields();
      renderCharacters();
      renderLines();
    }
  };
  els.charBaseVoiceSelect.onchange = () => {
    const ch = getSelectedCharacter();
    if (ch) {
      ch.base_voice = els.charBaseVoiceSelect.value;
      renderCharacters();
    }
  };
  els.charPitchSlider.oninput = () => {
    const ch = getSelectedCharacter();
    if (ch) {
      ch.pitch = parseFloat(els.charPitchSlider.value);
      els.charPitchVal.textContent = `${ch.pitch > 0 ? "+" : ""}${ch.pitch}`;
      renderCharacters();
    }
  };
  els.charSpeedSlider.oninput = () => {
    const ch = getSelectedCharacter();
    if (ch) {
      ch.speed = parseFloat(els.charSpeedSlider.value);
      els.charSpeedVal.textContent = `${ch.speed.toFixed(2)}x`;
      renderCharacters();
    }
  };
  els.charVolumeSlider.oninput = () => {
    const ch = getSelectedCharacter();
    if (ch) {
      ch.volume = parseFloat(els.charVolumeSlider.value);
      els.charVolumeVal.textContent = `${Math.round(ch.volume * 100)}%`;
    }
  };
  els.charEffectSelect.onchange = () => {
    const ch = getSelectedCharacter();
    if (ch) ch.effect = els.charEffectSelect.value;
  };
  els.previewCharVoiceBtn.onclick = previewSelectedCharacterVoice;
  els.bulkAssignCharBtn.onclick = () => {
    if (!state.project || !state.selectedLineIds.size) return;
    for (const l of state.project.lines) {
      if (state.selectedLineIds.has(l.id)) l.character_id = state.selectedCharacterId;
    }
    renderLines();
  };

  // Timeline Toolbar
  els.addLineBtn.onclick = addManualLine;
  els.importSrtBtn.onclick = () => els.srtFileInput.click();
  els.srtFileInput.onchange = async () => {
    const f = els.srtFileInput.files?.[0];
    if (!f || !state.project) return;
    const fd = new FormData();
    fd.append("file", f);
    fd.append("default_character_id", state.selectedCharacterId || "char_1");
    const res = await apiJson(`/api/projects/${state.project.project_id}/import-srt`, {
      method: "POST",
      body: fd,
    });
    state.project.lines = res.lines || [];
    renderLines();
    els.srtFileInput.value = "";
  };
  els.exportSrtBtn.onclick = async () => {
    if (!state.project) return;
    const res = await apiFetch(`/api/projects/${state.project.project_id}/export-srt?use_khmer=true`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(state.project.lines),
    });
    const txt = await res.text();
    const blob = new Blob([txt], { type: "text/plain;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "khmer_subtitles.srt";
    a.click();
  };
  els.autoAssignSpeakersBtn.onclick = () => {
    if (!state.project || state.project.characters.length < 2) return;
    const speakers = state.project.characters.slice(0, Math.min(3, state.project.characters.length));
    let idx = 0;
    let prevEnd = 0;
    state.project.lines.forEach((l, i) => {
      if (i > 0 && (l.start - prevEnd >= 0.9 || /[?!]$/.test((state.project.lines[i - 1].original_text || "").trim()))) {
        idx = (idx + 1) % speakers.length;
      }
      l.character_id = speakers[idx].id;
      prevEnd = l.end;
    });
    renderLines();
  };
  els.translateAllBtn.onclick = translateAllLines;
  els.synthesizeAllBtn.onclick = generateAllVoices;
  els.autoProcessBtn.onclick = runAutoTranscribeAndTranslate;

  els.selectAllLinesChk.onchange = () => {
    if (!state.project) return;
    if (els.selectAllLinesChk.checked) {
      state.project.lines.forEach((l) => state.selectedLineIds.add(l.id));
    } else {
      state.selectedLineIds.clear();
    }
    renderLines();
  };
  els.replaceAllBtn.onclick = () => {
    const find = els.findInput.value;
    const rep = els.replaceInput.value;
    if (!find || !state.project) return;
    for (const l of state.project.lines) {
      if (l.khmer_text) l.khmer_text = l.khmer_text.split(find).join(rep);
    }
    renderLines();
  };

  // Logo Controls
  els.uploadLogoBtn.onclick = () => els.logoFileInput.click();
  els.logoFileInput.onchange = async () => {
    const f = els.logoFileInput.files?.[0];
    if (!f || !state.project) return;
    const fd = new FormData();
    fd.append("file", f);
    const res = await apiJson(`/api/projects/${state.project.project_id}/upload-logo`, {
      method: "POST",
      body: fd,
    });
    state.project.logo.path = res.logo_path;
    state.project.logo.enabled = true;
    state.logoUrl = withToken(res.logo_url, true);
    els.logoEnabledToggle.checked = true;
    els.logoFileName.textContent = res.filename;
    updateLivePreviewOverlays();
  };
  els.logoEnabledToggle.onchange = () => {
    state.project.logo.enabled = els.logoEnabledToggle.checked;
    updateLivePreviewOverlays();
  };
  els.logoPosGrid.querySelectorAll(".pos-btn").forEach((btn) => {
    btn.onclick = () => {
      state.project.logo.position = btn.dataset.pos;
      els.logoPosGrid.querySelectorAll(".pos-btn").forEach((b) => b.classList.toggle("active", b === btn));
      updateLivePreviewOverlays();
    };
  });
  els.logoSizeSlider.oninput = () => {
    state.project.logo.scale_percent = parseFloat(els.logoSizeSlider.value);
    els.logoSizeVal.textContent = `${state.project.logo.scale_percent}%`;
    updateLivePreviewOverlays();
  };
  els.logoOpacitySlider.oninput = () => {
    state.project.logo.opacity = parseFloat(els.logoOpacitySlider.value);
    els.logoOpacityVal.textContent = `${Math.round(state.project.logo.opacity * 100)}%`;
    updateLivePreviewOverlays();
  };
  els.logoMarginSlider.oninput = () => {
    state.project.logo.margin_px = parseInt(els.logoMarginSlider.value, 10);
    els.logoMarginVal.textContent = `${state.project.logo.margin_px}px`;
    updateLivePreviewOverlays();
  };

  // Video Effects Controls
  if (els.aspectRatioGrid) {
    els.aspectRatioGrid.querySelectorAll("[data-aspect]").forEach((btn) => {
      btn.onclick = () => {
        state.project.effects.aspect_ratio = btn.dataset.aspect;
        els.aspectRatioGrid.querySelectorAll("[data-aspect]").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
      };
    });
  }
  els.fxBrightnessSlider.oninput = () => {
    state.project.effects.brightness = parseFloat(els.fxBrightnessSlider.value);
    els.fxBrightnessVal.textContent = state.project.effects.brightness.toFixed(2);
    updateLivePreviewOverlays();
  };
  els.fxContrastSlider.oninput = () => {
    state.project.effects.contrast = parseFloat(els.fxContrastSlider.value);
    els.fxContrastVal.textContent = state.project.effects.contrast.toFixed(2);
    updateLivePreviewOverlays();
  };
  els.fxSaturationSlider.oninput = () => {
    state.project.effects.saturation = parseFloat(els.fxSaturationSlider.value);
    els.fxSaturationVal.textContent = state.project.effects.saturation.toFixed(2);
    updateLivePreviewOverlays();
  };
  els.fxWarmthSlider.oninput = () => {
    state.project.effects.warmth = parseFloat(els.fxWarmthSlider.value);
    els.fxWarmthVal.textContent = state.project.effects.warmth.toFixed(2);
    updateLivePreviewOverlays();
  };
  els.fxVignetteToggle.onchange = () => {
    state.project.effects.vignette = els.fxVignetteToggle.checked;
    updateLivePreviewOverlays();
  };
  els.fxFlipToggle.onchange = () => {
    state.project.effects.flip_horizontal = els.fxFlipToggle.checked;
    updateLivePreviewOverlays();
  };
  els.fxFadeInInput.onchange = () => {
    state.project.effects.fade_in = Math.max(0, parseFloat(els.fxFadeInInput.value) || 0);
  };
  els.fxFadeOutInput.onchange = () => {
    state.project.effects.fade_out = Math.max(0, parseFloat(els.fxFadeOutInput.value) || 0);
  };
  els.burnSubsToggle.onchange = () => {
    state.project.effects.burn_subtitles = els.burnSubsToggle.checked;
  };
  els.subFontSizeInput.onchange = () => {
    state.project.effects.subtitle_font_size = parseInt(els.subFontSizeInput.value, 10) || 22;
  };
  els.subMarginVInput.onchange = () => {
    state.project.effects.subtitle_margin_v = parseInt(els.subMarginVInput.value, 10) || 28;
  };

  // Audio Mix & Export
  els.origVolSlider.oninput = () => {
    state.project.audio_mix.original_volume = parseFloat(els.origVolSlider.value);
    els.origVolVal.textContent = `${Math.round(state.project.audio_mix.original_volume * 100)}%`;
  };
  els.dubVolSlider.oninput = () => {
    state.project.audio_mix.dub_volume = parseFloat(els.dubVolSlider.value);
    els.dubVolVal.textContent = `${Math.round(state.project.audio_mix.dub_volume * 100)}%`;
  };
  els.autoDuckToggle.onchange = () => {
    state.project.audio_mix.auto_duck = els.autoDuckToggle.checked;
  };
  els.autoFitToggle.onchange = () => {
    state.project.audio_mix.auto_fit_timing = els.autoFitToggle.checked;
  };
  els.exportTopBtn.onclick = exportFinalVideo;
  els.exportMainBtn.onclick = exportFinalVideo;

  // Save & Projects Modal
  els.saveProjectBtn.onclick = async () => {
    await saveCurrentProject();
    setStatus(state.lang === "km" ? "បានរក្សាទុកគម្រោង!" : "Project saved!", "ready");
  };
  els.projectsModalBtn.onclick = async () => {
    const data = await apiJson("/api/projects/list");
    els.projectsList.innerHTML = "";
    for (const p of data.projects || []) {
      const row = document.createElement("div");
      row.className = "project-row";

      const info = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = p.name || "Untitled";
      const sub = document.createElement("div");
      sub.className = "hint-text";
      sub.textContent = `${p.line_count || 0} lines`;
      info.appendChild(title);
      info.appendChild(sub);

      const openBtn = document.createElement("button");
      openBtn.className = "btn btn-sm btn-secondary";
      openBtn.textContent = state.lang === "km" ? "បើក" : "Open";
      openBtn.onclick = async () => {
        const loaded = await apiJson(`/api/projects/${p.project_id}`);
        loadProjectIntoState(loaded);
        els.projectsModal.classList.add("hidden");
      };
      row.appendChild(info);
      row.appendChild(openBtn);
      els.projectsList.appendChild(row);
    }
    els.projectsModal.classList.remove("hidden");
  };
  els.closeProjectsModalBtn.onclick = () => els.projectsModal.classList.add("hidden");
  els.newProjectModalBtn.onclick = async () => {
    await createNewProject();
    els.projectsModal.classList.add("hidden");
  };
}

function getCookieValue(name) {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

async function init() {
  cacheElements();
  wireEvents();
  try {
    if (window.khmerDubDesktop?.getApiToken) {
      state.apiToken = await window.khmerDubDesktop.getApiToken();
    } else {
      state.apiToken = getCookieValue("khmerdub_token");
    }
    state.presets = await apiJson("/api/presets");
    await createNewProject();
    applyLanguage("km");
    setStatus(t("readyStatus"), "ready");
  } catch (err) {
    setStatus(`Init error: ${err.message}`, "error");
  }
}

document.addEventListener("DOMContentLoaded", init);
