import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";

type TtsEngine = "piper" | "edge";

interface PlaybackState {
  status: "idle" | "playing" | "paused";
  chunk_index: number;
  total_chunks: number;
  chunk_progress?: number;
  overall_progress?: number;
  active_word_index?: number;
  current_text: string;
  current_section?: string;
  engine?: TtsEngine;
  voice: string;
  lang?: string;
  speed: number;
  volume?: number;
  meta?: {
    source?: string;
    step_index?: number;
    transcript_path?: string;
  };
  last_error?: string;
}

interface GravyConfig {
  enabled: boolean;
  engine: TtsEngine;
  voice: string;
  edge_voice: string;
  edge_voice_en?: string;
  speed: number;
  volume: number;
  max_chars: number;
  interrupt_on_new_prompt: boolean;
  announce_code_blocks: boolean;
  read_progress_updates: boolean;
  floating_widget: boolean;
  widget_only_in_antigravity: boolean;
  auto_detect_language?: boolean;
  brief_mode?: boolean;
  brief_threshold_chars?: number;
  pronunciation_enabled?: boolean;
  hotkeys_enabled?: boolean;
  completion_chime?: boolean;
  only_active_chat?: boolean;
}

interface CatalogVoice {
  id: string;
  label: string;
}

interface ChatMessage {
  step_index: number;
  created_at: string;
  preview: string;
  char_count: number;
}

interface ConversationSummary {
  conversation_id: string;
  title: string;
  project?: string;
  age?: string;
  transcript_path: string;
  updated_at: number;
}

interface Snapshot {
  playback: PlaybackState;
  config: GravyConfig;
  voices: string[];
  catalog_voices?: CatalogVoice[];
  edge_voices?: CatalogVoice[];
  edge_voices_en?: CatalogVoice[];
  pronunciation_custom?: Record<string, string>;
  widget_running?: boolean;
  transcript_path?: string;
  messages?: ChatMessage[];
  conversations?: ConversationSummary[];
}

const el = {
  statusBadge: document.getElementById("status-badge") as HTMLSpanElement,
  autoEnabled: document.getElementById("auto-enabled") as HTMLInputElement,
  progressLabel: document.getElementById("progress-label") as HTMLSpanElement,
  progressBar: document.getElementById("progress-bar") as HTMLDivElement,
  currentSentence: document.getElementById("current-sentence") as HTMLParagraphElement,
  btnPrev: document.getElementById("btn-prev") as HTMLButtonElement,
  btnPlayPause: document.getElementById("btn-play-pause") as HTMLButtonElement,
  btnNext: document.getElementById("btn-next") as HTMLButtonElement,
  btnStop: document.getElementById("btn-stop") as HTMLButtonElement,
  btnEnginePiper: document.getElementById("btn-engine-piper") as HTMLButtonElement,
  btnEngineEdge: document.getElementById("btn-engine-edge") as HTMLButtonElement,
  speedRange: document.getElementById("speed-range") as HTMLInputElement,
  speedValue: document.getElementById("speed-value") as HTMLElement,
  volumeRange: document.getElementById("volume-range") as HTMLInputElement,
  volumeValue: document.getElementById("volume-value") as HTMLElement,
  voiceLabel: document.getElementById("voice-label") as HTMLLabelElement,
  voiceSelect: document.getElementById("voice-select") as HTMLSelectElement,
  btnDownloadVoice: document.getElementById("btn-download-voice") as HTMLButtonElement,
  voiceEnRow: document.getElementById("voice-en-row") as HTMLDivElement,
  voiceEnSelect: document.getElementById("voice-en-select") as HTMLSelectElement,
  chkBriefMode: document.getElementById("chk-brief-mode") as HTMLInputElement,
  chkAutoLang: document.getElementById("chk-auto-lang") as HTMLInputElement,
  chkPronunciation: document.getElementById("chk-pronunciation") as HTMLInputElement,
  chkHotkeys: document.getElementById("chk-hotkeys") as HTMLInputElement,
  chkChime: document.getElementById("chk-chime") as HTMLInputElement,
  chkOnlyActiveChat: document.getElementById("chk-only-active-chat") as HTMLInputElement,
  chkInterrupt: document.getElementById("chk-interrupt") as HTMLInputElement,
  chkAnnounceCode: document.getElementById("chk-announce-code") as HTMLInputElement,
  chkProgressUpdates: document.getElementById("chk-progress-updates") as HTMLInputElement,
  chkFloatingWidget: document.getElementById("chk-floating-widget") as HTMLInputElement,
  chkOnlyAntigravity: document.getElementById("chk-only-antigravity") as HTMLInputElement,
  pronForm: document.getElementById("pron-form") as HTMLFormElement,
  pronTerm: document.getElementById("pron-term") as HTMLInputElement,
  pronSpoken: document.getElementById("pron-spoken") as HTMLInputElement,
  pronList: document.getElementById("pron-list") as HTMLDivElement,
  btnTestChime: document.getElementById("btn-test-chime") as HTMLButtonElement,
  customSpeakForm: document.getElementById("custom-speak-form") as HTMLFormElement,
  customSpeakInput: document.getElementById("custom-speak-input") as HTMLInputElement,
  btnRefresh: document.getElementById("btn-refresh") as HTMLButtonElement,
  conversationSelect: document.getElementById("conversation-select") as HTMLSelectElement,
  messagesList: document.getElementById("messages-list") as HTMLDivElement,
  toastBar: document.getElementById("toast-bar") as HTMLElement,
};

let latestSnapshot: Snapshot | null = null;
let lastTranscriptPath = "";
let lastRenderedEngine: TtsEngine | null = null;
let pollTimer: number | undefined;
let pollInFlight = false;
let toastTimer: number | undefined;
let volumeDebounceTimer: number | undefined;
let voiceBeingDownloaded = false;

const app = new App({ name: "GravyVoz", version: "0.3.0" }, {});

function showToast(msg: string, durationMs = 2800): void {
  el.toastBar.textContent = msg;
  el.toastBar.hidden = false;
  if (toastTimer !== undefined) {
    window.clearTimeout(toastTimer);
  }
  toastTimer = window.setTimeout(() => {
    el.toastBar.hidden = true;
  }, durationMs);
}

function applyThemeContext(ctx: ReturnType<App["getHostContext"]>): void {
  if (!ctx) return;
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
}

function renderVoices(snap: Snapshot): void {
  const activeEngine: TtsEngine = snap.config.engine === "edge" ? "edge" : "piper";
  const engineChanged = lastRenderedEngine !== activeEngine;
  lastRenderedEngine = activeEngine;

  el.btnEnginePiper.classList.toggle("is-active", activeEngine === "piper");
  el.btnEngineEdge.classList.toggle("is-active", activeEngine === "edge");
  el.voiceLabel.textContent =
    activeEngine === "edge" ? "Voz neural (Edge TTS)" : "Voz local (Piper)";

  if (activeEngine === "edge") {
    const edgeVoices = snap.edge_voices || [];
    const currentEdgeVoice = snap.config.edge_voice || "es-MX-DaliaNeural";
    el.voiceSelect.innerHTML = "";
    for (const item of edgeVoices) {
      const opt = document.createElement("option");
      opt.value = item.id;
      opt.textContent = item.label;
      el.voiceSelect.appendChild(opt);
    }
    el.voiceSelect.value = currentEdgeVoice;
    el.btnDownloadVoice.hidden = true;

    const showEnVoice = Boolean(snap.config.auto_detect_language ?? true);
    el.voiceEnRow.hidden = !showEnVoice;
    if (showEnVoice) {
      const enVoices = snap.edge_voices_en || [];
      const currentEn = snap.config.edge_voice_en || "en-US-AndrewNeural";
      el.voiceEnSelect.innerHTML = "";
      for (const item of enVoices) {
        const opt = document.createElement("option");
        opt.value = item.id;
        opt.textContent = item.label;
        el.voiceEnSelect.appendChild(opt);
      }
      el.voiceEnSelect.value = currentEn;
    }
    return;
  }

  el.voiceEnRow.hidden = true;

  const installed = new Set(snap.voices || []);
  const catalog = snap.catalog_voices || [];
  const catalogMap = new Map(catalog.map((c) => [c.id, c.label]));
  const currentVoice = snap.config.voice;

  const previousSelection = engineChanged ? currentVoice : el.voiceSelect.value || currentVoice;
  el.voiceSelect.innerHTML = "";

  const installedGroup = document.createElement("optgroup");
  installedGroup.label = "Instaladas localmente";
  for (const id of snap.voices || []) {
    const opt = document.createElement("option");
    opt.value = id;
    opt.textContent = catalogMap.get(id) || id;
    installedGroup.appendChild(opt);
  }
  el.voiceSelect.appendChild(installedGroup);

  const downloadable = catalog.filter((c) => !installed.has(c.id));
  if (downloadable.length > 0) {
    const dlGroup = document.createElement("optgroup");
    dlGroup.label = "Disponibles para descargar";
    for (const item of downloadable) {
      const opt = document.createElement("option");
      opt.value = item.id;
      opt.textContent = `⬇ ${item.label}`;
      dlGroup.appendChild(opt);
    }
    el.voiceSelect.appendChild(dlGroup);
  }

  const target =
    installed.has(previousSelection) || downloadable.some((d) => d.id === previousSelection)
      ? previousSelection
      : currentVoice;
  if (target) {
    el.voiceSelect.value = target;
  }

  const selected = el.voiceSelect.value;
  const needsDownload = Boolean(selected) && !installed.has(selected);
  el.btnDownloadVoice.hidden = !needsDownload;
  el.btnDownloadVoice.disabled = voiceBeingDownloaded;
  el.btnDownloadVoice.textContent = voiceBeingDownloaded ? "Descargando..." : "Descargar";
}

function renderPronunciations(snap: Snapshot): void {
  const custom = snap.pronunciation_custom || {};
  const entries = Object.entries(custom);
  el.pronList.innerHTML = "";
  if (entries.length === 0) {
    const empty = document.createElement("p");
    empty.className = "gv-muted gv-empty";
    empty.textContent = "Sin reglas personalizadas todavía (usando diccionario base).";
    el.pronList.appendChild(empty);
    return;
  }

  for (const [term, spoken] of entries) {
    const row = document.createElement("div");
    row.className = "gv-pron-item";

    const txt = document.createElement("span");
    txt.textContent = spoken ? `${term} → ${spoken}` : `${term} → (desactivado)`;

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "gv-btn gv-btn-ghost gv-btn-sm";
    delBtn.textContent = "✕";
    delBtn.title = "Eliminar regla";
    delBtn.addEventListener("click", () => {
      const nextMap: Record<string, string> = { ...custom };
      delete nextMap[term];
      void callServer("gravyvoz_update_pronunciation", { custom_map: nextMap });
    });

    row.appendChild(txt);
    row.appendChild(delBtn);
    el.pronList.appendChild(row);
  }
}

function renderConversations(snap: Snapshot): void {
  const convs = snap.conversations;
  if (!convs) return;
  el.conversationSelect.innerHTML = "";
  if (convs.length === 0) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "Sin conversaciones recientes";
    el.conversationSelect.appendChild(opt);
    return;
  }
  for (const conv of convs) {
    const opt = document.createElement("option");
    opt.value = conv.transcript_path;
    const meta = [conv.age, conv.project].filter(Boolean).join(" · ");
    opt.textContent = meta ? `[${meta}] ${conv.title}` : conv.title;
    el.conversationSelect.appendChild(opt);
  }
  if (lastTranscriptPath) {
    el.conversationSelect.value = lastTranscriptPath;
  }
}

function renderMessages(snap: Snapshot): void {
  if (!snap.messages) return;
  const messages = snap.messages;
  const activeStep = snap.playback.status !== "idle" ? snap.playback.meta?.step_index : undefined;

  el.messagesList.innerHTML = "";
  if (messages.length === 0) {
    const empty = document.createElement("p");
    empty.className = "gv-muted gv-empty";
    empty.textContent = "Aún no hay respuestas de asistente registradas.";
    el.messagesList.appendChild(empty);
    return;
  }

  for (let i = 0; i < messages.length; i++) {
    const msg = messages[i];
    const row = document.createElement("div");
    row.className = "gv-msg-item" + (activeStep === msg.step_index ? " is-active" : "");

    const body = document.createElement("div");
    body.className = "gv-msg-body";

    const meta = document.createElement("div");
    meta.className = "gv-msg-meta";
    const stepText = msg.step_index >= 0 ? `Paso ${msg.step_index}` : `Mensaje ${i + 1}`;
    meta.textContent = `${stepText} · ${msg.char_count} caracteres`;

    const preview = document.createElement("div");
    preview.className = "gv-msg-preview";
    preview.textContent = msg.preview;

    body.appendChild(meta);
    body.appendChild(preview);

    const btn = document.createElement("button");
    btn.className = "gv-btn gv-btn-secondary gv-btn-sm";
    btn.textContent = "▶ Escuchar";
    btn.addEventListener("click", () => {
      void callControl({
        action: "play_message",
        step_index: msg.step_index,
        message_index: i,
        transcript_path: lastTranscriptPath,
      });
    });

    row.appendChild(body);
    row.appendChild(btn);
    el.messagesList.appendChild(row);
  }
}

function renderSnapshot(snap: Snapshot): void {
  const prevMessages = latestSnapshot?.messages;
  const prevConvs = latestSnapshot?.conversations;
  if (!snap.messages && prevMessages) {
    snap.messages = prevMessages;
  }
  if (!snap.conversations && prevConvs) {
    snap.conversations = prevConvs;
  }
  latestSnapshot = snap;
  if (snap.transcript_path) {
    lastTranscriptPath = snap.transcript_path;
  }

  const pb = snap.playback;
  const cfg = snap.config;

  el.statusBadge.className = `gv-badge gv-badge-${pb.status}`;
  if (pb.status === "playing") {
    el.statusBadge.textContent = "Reproduciendo";
    el.btnPlayPause.textContent = "⏸ Pausar";
  } else if (pb.status === "paused") {
    el.statusBadge.textContent = "Pausado";
    el.btnPlayPause.textContent = "▶ Reanudar";
  } else {
    el.statusBadge.textContent = "Listo";
    el.btnPlayPause.textContent = "▶ Leer última";
  }

  const total = pb.total_chunks || 0;
  const current = total > 0 ? Math.min(total, pb.chunk_index + 1) : 0;
  const langTag = pb.status !== "idle" && pb.lang === "en" ? " · EN" : "";
  el.progressLabel.textContent =
    pb.status !== "idle" && pb.current_section
      ? `§ ${pb.current_section}${langTag} · ${current} / ${total}`
      : `${current} / ${total}${langTag}`;
  const pct =
    pb.overall_progress !== undefined && pb.status !== "idle"
      ? Math.round(Math.max(0, Math.min(1, pb.overall_progress)) * 100)
      : total > 0
        ? Math.round((current / total) * 100)
        : 0;
  el.progressBar.style.width = `${pct}%`;

  if (pb.status !== "idle" && pb.current_text) {
    const words = pb.current_text.trim().split(/\s+/);
    const activeIdx = pb.active_word_index ?? -1;
    el.currentSentence.innerHTML = "";
    words.forEach((word, idx) => {
      if (idx > 0) {
        el.currentSentence.appendChild(document.createTextNode(" "));
      }
      const span = document.createElement("span");
      span.textContent = word;
      if (activeIdx < 0) {
        span.className = "gv-w-next";
      } else if (idx < activeIdx) {
        span.className = "gv-w-done";
      } else if (idx === activeIdx) {
        span.className = "gv-w-active";
      } else {
        span.className = "gv-w-next";
      }
      el.currentSentence.appendChild(span);
    });
  } else {
    el.currentSentence.textContent =
      pb.current_text ||
      (pb.last_error
        ? pb.last_error
        : "Pulsa 'Leer última' o elige cualquier respuesta del chat.");
  }

  const hasQueue = pb.status !== "idle" && total > 0;
  el.btnPrev.disabled = !hasQueue || pb.chunk_index <= 0;
  el.btnNext.disabled = !hasQueue || pb.chunk_index >= total - 1;
  el.btnStop.disabled = pb.status === "idle";

  el.autoEnabled.checked = Boolean(cfg.enabled);
  el.chkBriefMode.checked = Boolean(cfg.brief_mode ?? false);
  el.chkAutoLang.checked = Boolean(cfg.auto_detect_language ?? true);
  el.chkPronunciation.checked = Boolean(cfg.pronunciation_enabled ?? true);
  el.chkHotkeys.checked = Boolean(cfg.hotkeys_enabled ?? true);
  el.chkChime.checked = Boolean(cfg.completion_chime ?? true);
  el.chkOnlyActiveChat.checked = Boolean(cfg.only_active_chat ?? true);
  el.chkInterrupt.checked = Boolean(cfg.interrupt_on_new_prompt);
  el.chkAnnounceCode.checked = Boolean(cfg.announce_code_blocks);
  el.chkProgressUpdates.checked = Boolean(cfg.read_progress_updates);
  el.chkFloatingWidget.checked =
    snap.widget_running !== undefined ? Boolean(snap.widget_running) : Boolean(cfg.floating_widget);
  el.chkOnlyAntigravity.checked = Boolean(cfg.widget_only_in_antigravity);

  if (document.activeElement !== el.speedRange) {
    el.speedRange.value = String(cfg.speed);
  }
  el.speedValue.textContent = `${Number(el.speedRange.value).toFixed(2)}x`;

  const volPct = Math.round((cfg.volume ?? 1.0) * 100);
  if (document.activeElement !== el.volumeRange) {
    el.volumeRange.value = String(volPct);
  }
  el.volumeValue.textContent = `${Number(el.volumeRange.value)}%`;

  renderVoices(snap);
  renderPronunciations(snap);
  renderConversations(snap);
  renderMessages(snap);
  scheduleNextPoll();
}

function scheduleNextPoll(): void {
  if (pollTimer !== undefined) {
    window.clearTimeout(pollTimer);
  }
  if (document.hidden) return;
  const delay = latestSnapshot?.playback.status === "playing" ? 250 : 2500;
  pollTimer = window.setTimeout(() => {
    void refreshState(false);
  }, delay);
}

async function callServer(name: string, args: Record<string, unknown>): Promise<Snapshot | null> {
  const res = await app.callServerTool({ name, arguments: args });
  const structured = res?.structuredContent as unknown as Snapshot | undefined;
  if (res?.isError) {
    const firstText = res.content?.find((c) => c.type === "text");
    if (firstText && "text" in firstText && firstText.text) {
      showToast(firstText.text, 4000);
    }
  }
  if (structured && structured.playback) {
    renderSnapshot(structured);
    return structured;
  }
  return null;
}

async function refreshState(includeMessages: boolean): Promise<void> {
  if (pollInFlight) return;
  pollInFlight = true;
  try {
    await callServer("gravyvoz_get_state", {
      include_messages: includeMessages,
      transcript_path: lastTranscriptPath,
    });
  } catch {
    // Silent on transient poll hiccups
  } finally {
    pollInFlight = false;
    scheduleNextPoll();
  }
}

async function callControl(args: Record<string, unknown>): Promise<void> {
  try {
    await callServer("gravyvoz_control", args);
  } catch (err) {
    showToast(`Error: ${String(err)}`);
  }
}

async function updateConfig(args: Record<string, unknown>): Promise<void> {
  try {
    await callServer("gravyvoz_update_config", args);
  } catch (err) {
    showToast(`No se pudo guardar la configuración: ${String(err)}`);
  }
}

el.autoEnabled.addEventListener("change", () => {
  void updateConfig({ enabled: el.autoEnabled.checked });
});

el.chkBriefMode.addEventListener("change", () => {
  void updateConfig({ brief_mode: el.chkBriefMode.checked });
});

el.chkAutoLang.addEventListener("change", () => {
  void updateConfig({ auto_detect_language: el.chkAutoLang.checked });
});

el.chkPronunciation.addEventListener("change", () => {
  void updateConfig({ pronunciation_enabled: el.chkPronunciation.checked });
});

el.chkHotkeys.addEventListener("change", () => {
  void updateConfig({ hotkeys_enabled: el.chkHotkeys.checked });
});

el.chkChime.addEventListener("change", () => {
  void updateConfig({ completion_chime: el.chkChime.checked });
});

el.chkOnlyActiveChat.addEventListener("change", () => {
  void updateConfig({ only_active_chat: el.chkOnlyActiveChat.checked });
});

el.voiceEnSelect.addEventListener("change", () => {
  if (el.voiceEnSelect.value) {
    void updateConfig({ edge_voice_en: el.voiceEnSelect.value });
  }
});

el.pronForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const term = el.pronTerm.value.trim();
  if (!term) return;
  const spoken = el.pronSpoken.value.trim();
  const nextMap: Record<string, string> = {
    ...(latestSnapshot?.pronunciation_custom || {}),
    [term]: spoken,
  };
  el.pronTerm.value = "";
  el.pronSpoken.value = "";
  void callServer("gravyvoz_update_pronunciation", { custom_map: nextMap });
});

el.btnTestChime.addEventListener("click", () => {
  void callControl({ action: "test_chime" });
});

el.chkInterrupt.addEventListener("change", () => {
  void updateConfig({ interrupt_on_new_prompt: el.chkInterrupt.checked });
});

el.chkAnnounceCode.addEventListener("change", () => {
  void updateConfig({ announce_code_blocks: el.chkAnnounceCode.checked });
});

el.chkProgressUpdates.addEventListener("change", () => {
  void updateConfig({ read_progress_updates: el.chkProgressUpdates.checked });
});

el.chkFloatingWidget.addEventListener("change", () => {
  void updateConfig({ floating_widget: el.chkFloatingWidget.checked });
});

el.chkOnlyAntigravity.addEventListener("change", () => {
  void updateConfig({ widget_only_in_antigravity: el.chkOnlyAntigravity.checked });
});

el.speedRange.addEventListener("input", () => {
  el.speedValue.textContent = `${Number(el.speedRange.value).toFixed(2)}x`;
});

el.speedRange.addEventListener("change", () => {
  void updateConfig({ speed: Number(el.speedRange.value) });
});

el.volumeRange.addEventListener("input", () => {
  const pct = Number(el.volumeRange.value);
  el.volumeValue.textContent = `${pct}%`;
  if (volumeDebounceTimer !== undefined) {
    window.clearTimeout(volumeDebounceTimer);
  }
  volumeDebounceTimer = window.setTimeout(() => {
    void updateConfig({ volume: pct / 100 });
  }, 120);
});

el.volumeRange.addEventListener("change", () => {
  if (volumeDebounceTimer !== undefined) {
    window.clearTimeout(volumeDebounceTimer);
  }
  const pct = Number(el.volumeRange.value);
  el.volumeValue.textContent = `${pct}%`;
  void updateConfig({ volume: pct / 100 });
});

el.btnEnginePiper.addEventListener("click", () => {
  void updateConfig({ engine: "piper" });
});

el.btnEngineEdge.addEventListener("click", () => {
  void updateConfig({ engine: "edge" });
});

el.voiceSelect.addEventListener("change", () => {
  const selected = el.voiceSelect.value;
  const activeEngine = latestSnapshot?.config.engine === "edge" ? "edge" : "piper";
  if (activeEngine === "edge") {
    void updateConfig({ edge_voice: selected });
    return;
  }

  const installed = new Set(latestSnapshot?.voices || []);
  if (installed.has(selected)) {
    el.btnDownloadVoice.hidden = true;
    void updateConfig({ voice: selected });
  } else {
    el.btnDownloadVoice.hidden = false;
  }
});

el.btnDownloadVoice.addEventListener("click", async () => {
  const target = el.voiceSelect.value;
  if (!target || voiceBeingDownloaded) return;
  voiceBeingDownloaded = true;
  el.btnDownloadVoice.disabled = true;
  el.btnDownloadVoice.textContent = "Descargando...";
  showToast(`Descargando voz ${target}...`, 6000);
  try {
    await callServer("gravyvoz_download_voice", { voice_name: target });
    showToast(`Voz ${target} instalada y activada.`);
  } catch (err) {
    showToast(`Error al descargar: ${String(err)}`, 4500);
  } finally {
    voiceBeingDownloaded = false;
    if (latestSnapshot) {
      renderVoices(latestSnapshot);
    }
  }
});

el.btnPlayPause.addEventListener("click", () => {
  const status = latestSnapshot?.playback.status ?? "idle";
  if (status === "idle") {
    void callControl({ action: "play_latest", transcript_path: lastTranscriptPath });
  } else {
    void callControl({ action: "toggle_pause" });
  }
});

el.btnStop.addEventListener("click", () => {
  void callControl({ action: "stop" });
});

el.btnPrev.addEventListener("click", () => {
  void callControl({ action: "prev" });
});

el.btnNext.addEventListener("click", () => {
  void callControl({ action: "next" });
});

el.btnRefresh.addEventListener("click", () => {
  void refreshState(true);
});

el.conversationSelect.addEventListener("change", () => {
  const tp = el.conversationSelect.value;
  if (!tp) return;
  lastTranscriptPath = tp;
  void callControl({ action: "select_conversation", transcript_path: tp });
});

el.customSpeakForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = el.customSpeakInput.value.trim();
  if (!text) return;
  el.customSpeakInput.value = "";
  void callControl({ action: "play_text", text });
});

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    void refreshState(true);
  } else if (pollTimer !== undefined) {
    window.clearTimeout(pollTimer);
  }
});

// Register handlers BEFORE connecting.
app.ontoolinput = () => {
  el.currentSentence.textContent = "Conectando con GravyVoz...";
};

app.ontoolresult = (result) => {
  const structured = result?.structuredContent as unknown as Snapshot | undefined;
  if (structured && structured.playback) {
    renderSnapshot(structured);
  }
};

app.onhostcontextchanged = (ctx) => {
  applyThemeContext(ctx);
};

async function init(): Promise<void> {
  await app.connect();
  applyThemeContext(app.getHostContext());
  await refreshState(true);
}

void init();
