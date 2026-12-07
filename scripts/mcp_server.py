from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from audio_engine import AudioEngine
from cleaner import clean_for_speech_segments
from config import VALID_ENGINES, load_config, load_state, save_config, save_state
from edge_tts_synth import EDGE_SPANISH_VOICES
from lang_detect import EDGE_ENGLISH_VOICES
from paths import (
    MODELS_DIR,
    UI_DIST_HTML,
    append_log,
    get_python_exe,
    list_voice_models,
)
from process_ctl import (
    close_floating_widget,
    is_widget_running,
    launch_floating_widget,
    stop_playback,
)
from pronunciation import load_custom_pronunciations, save_custom_pronunciations
from transcript import (
    extract_last_assistant_reply,
    list_assistant_messages,
    list_recent_conversations,
    resolve_active_transcript_path,
)

APP_URI = "ui://gravy-voz/app.html"
APP_MIME_TYPE = "text/html;profile=mcp-app"

SPANISH_VOICE_CATALOG = [
    {"id": "es_MX-claude-high", "label": "Español México — Claude (Alta)"},
    {"id": "es_MX-ald-medium", "label": "Español México — Ald (Media)"},
    {"id": "es_ES-davefx-medium", "label": "Español España — Davefx (Media)"},
    {"id": "es_ES-sharvard-medium", "label": "Español España — Sharvard (Media)"},
    {"id": "es_AR-daniela-high", "label": "Español Argentina — Daniela (Alta)"},
]

_VOICE_NAME_RE = re.compile(r"^[a-z]{2}_[A-Z]{2}-[a-zA-Z0-9_]+-[a-z_]+$")

PANE_META: dict[str, Any] = {
    "ui": {"resourceUri": APP_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "GravyVoz"},
            {"type": "global", "title": "GravyVoz"},
        ]
    },
}

APP_ONLY_META: dict[str, Any] = {
    "ui": {"visibility": ["app"]},
}

engine = AudioEngine()
mcp = MCPServer(
    name="gravyvoz",
    title="GravyVoz",
    description="Reproductor local de voz Piper TTS para leer respuestas del chat de Antigravity.",
    version="0.3.0",
    log_level="WARNING",
)


def _strip_message_content(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "step_index": m["step_index"],
            "created_at": m["created_at"],
            "preview": m["preview"],
            "char_count": m["char_count"],
        }
        for m in messages
    ]


def _resolve_preferred_transcript(transcript_path: str = "") -> str:
    return resolve_active_transcript_path(transcript_path, load_state())


def _build_snapshot(
    *,
    include_messages: bool = False,
    transcript_path: str = "",
) -> dict[str, Any]:
    cfg = load_config()
    snapshot: dict[str, Any] = {
        "playback": engine.get_state(),
        "config": cfg,
        "voices": list_voice_models(),
        "catalog_voices": SPANISH_VOICE_CATALOG,
        "edge_voices": EDGE_SPANISH_VOICES,
        "edge_voices_en": EDGE_ENGLISH_VOICES,
        "pronunciation_custom": load_custom_pronunciations(),
        "widget_running": is_widget_running(),
    }
    if include_messages:
        resolved_path, messages = list_assistant_messages(
            _resolve_preferred_transcript(transcript_path),
            limit=15,
        )
        snapshot["transcript_path"] = resolved_path
        snapshot["messages"] = _strip_message_content(messages)
        snapshot["conversations"] = list_recent_conversations(limit=15)
    return snapshot


def _make_result(text: str, structured: dict[str, Any], *, is_error: bool = False) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structuredContent=structured,
        isError=is_error,
    )


@mcp.resource(
    APP_URI,
    name="GravyVoz UI",
    title="GravyVoz Player",
    description="Interfaz de control local de lectura de voz para Antigravity.",
    mime_type=APP_MIME_TYPE,
    meta={"ui": {"prefersBorder": False}},
)
def get_app_html() -> str:
    override = os.environ.get("GRAVYVOZ_APP_HTML", "").strip()
    target = Path(override) if override else UI_DIST_HTML
    if target.is_file():
        return target.read_text(encoding="utf-8")
    return (
        "<!DOCTYPE html><html lang='es'><body style='font-family:sans-serif;padding:16px'>"
        "<h3>GravyVoz</h3><p>No se encontró el archivo compilado de la interfaz "
        f"(<code>{target}</code>). Ejecuta <code>npm run build</code> en <code>ui/</code>.</p>"
        "</body></html>"
    )


@mcp.tool(
    name="open_gravyvoz",
    title="GravyVoz",
    description=(
        "Abre el panel de control de GravyVoz en Antigravity para reproducir, pausar, "
        "detener, ajustar velocidad o voz local Piper TTS y escuchar mensajes del chat."
    ),
    meta=PANE_META,
)
def open_gravyvoz(transcript_path: str = "") -> CallToolResult:
    snap = _build_snapshot(include_messages=True, transcript_path=transcript_path)
    pb = snap["playback"]
    cfg = snap["config"]
    engine_label = "Edge TTS" if cfg["engine"] == "edge" else "Piper local"
    active_voice = cfg["edge_voice"] if cfg["engine"] == "edge" else cfg["voice"]
    summary = (
        f"Panel GravyVoz abierto. Estado: {pb['status']} | "
        f"Auto-lectura: {'activa' if cfg['enabled'] else 'pausada'} | "
        f"Motor: {engine_label} | Voz: {active_voice} ({cfg['speed']}x)."
    )
    return _make_result(summary, snap)


@mcp.tool(
    name="gravyvoz_get_state",
    title="Obtener estado de GravyVoz",
    description="Devuelve el estado de reproducción, configuración, voces y mensajes recientes.",
    meta=APP_ONLY_META,
)
def gravyvoz_get_state(
    include_messages: bool = False,
    transcript_path: str = "",
) -> CallToolResult:
    snap = _build_snapshot(
        include_messages=include_messages,
        transcript_path=transcript_path,
    )
    return _make_result("OK", snap)


@mcp.tool(
    name="gravyvoz_control",
    title="Controlar reproducción de GravyVoz",
    description="Ejecuta acciones de reproducción: play_latest, play_message, play_text, pause, resume, toggle_pause, stop, prev, next, replay.",
    meta=APP_ONLY_META,
)
def gravyvoz_control(
    action: str,
    text: str = "",
    message_index: int = -1,
    step_index: int = -1,
    transcript_path: str = "",
) -> CallToolResult:
    act = (action or "").strip().lower()
    cfg = load_config()
    preferred = _resolve_preferred_transcript(transcript_path)

    if act == "pause":
        engine.pause()
    elif act == "resume":
        engine.resume()
    elif act == "toggle_pause":
        pb = engine.get_state()
        if pb["status"] == "idle":
            act = "replay"
        else:
            engine.toggle_pause()
    elif act == "stop":
        stop_playback()
        engine.stop()
    elif act == "prev":
        engine.skip(-1)
    elif act == "next":
        engine.skip(1)
    elif act == "show_widget":
        launch_floating_widget()
    elif act == "hide_widget":
        close_floating_widget()
    elif act == "test_chime":
        engine.play_chime("done")
    elif act == "select_conversation":
        target_tp = str(transcript_path or "").strip()
        if target_tp:
            st = load_state()
            st["focused_transcript_path"] = target_tp
            # Extract conversation_id from .../brain/<conv_id>/.system_generated/logs/...
            parts = Path(target_tp).parts
            for idx, part in enumerate(parts):
                if part == "brain" and idx + 1 < len(parts):
                    st["focused_conversation_id"] = parts[idx + 1]
                    break
            save_state(st)
            preferred = target_tp
            snap = _build_snapshot(include_messages=True, transcript_path=preferred)
            return _make_result("Pestaña seleccionada para lectura.", snap)
    elif act == "play_text":
        segments = clean_for_speech_segments(
            text,
            max_chars=int(cfg["max_chars"]),
            announce_code_blocks=bool(cfg["announce_code_blocks"]),
        )
        cleaned = " ".join(s["text"] for s in segments).strip()
        if not cleaned:
            return _make_result(
                "No hay texto legible para reproducir.",
                _build_snapshot(include_messages=False, transcript_path=preferred),
                is_error=True,
            )
        stop_playback()
        active_engine = str(cfg["engine"])
        active_voice = str(cfg["edge_voice"] if active_engine == "edge" else cfg["voice"])
        engine.play_text(
            cleaned,
            engine=active_engine,
            voice=active_voice,
            speed=float(cfg["speed"]),
            meta={"source": "custom_text"},
            segments=segments,
        )
    elif act in ("play_latest", "play_message"):
        resolved_path, messages = list_assistant_messages(preferred, limit=30)
        chosen: dict[str, Any] | None = None
        if act == "play_latest" and messages:
            chosen = messages[0]
        elif act == "play_message" and messages:
            if step_index >= 0:
                chosen = next((m for m in messages if m["step_index"] == step_index), None)
            if chosen is None and 0 <= message_index < len(messages):
                chosen = messages[message_index]
            if chosen is None and step_index < 0 and message_index < 0:
                chosen = messages[0]

        if chosen is None:
            extracted = extract_last_assistant_reply(resolved_path or preferred)
            if extracted is not None:
                chosen = {"step_index": extracted[0], "content": extracted[1]}

        if chosen is None:
            return _make_result(
                "No se encontraron respuestas en el chat actual.",
                _build_snapshot(include_messages=True, transcript_path=preferred),
                is_error=True,
            )

        segments = clean_for_speech_segments(
            str(chosen["content"]),
            max_chars=int(cfg["max_chars"]),
            announce_code_blocks=bool(cfg["announce_code_blocks"]),
            brief=bool(cfg.get("brief_mode", False)),
            brief_threshold_chars=int(cfg.get("brief_threshold_chars", 600)),
        )
        cleaned = " ".join(s["text"] for s in segments).strip()
        if not cleaned:
            return _make_result(
                "El mensaje seleccionado no contiene texto legible.",
                _build_snapshot(include_messages=False, transcript_path=preferred),
                is_error=True,
            )
        stop_playback()
        active_engine = str(cfg["engine"])
        active_voice = str(cfg["edge_voice"] if active_engine == "edge" else cfg["voice"])
        engine.play_text(
            cleaned,
            engine=active_engine,
            voice=active_voice,
            speed=float(cfg["speed"]),
            meta={
                "source": "chat_message",
                "step_index": chosen.get("step_index", -1),
                "transcript_path": resolved_path or preferred,
            },
            segments=segments,
        )

    if act == "replay":
        stop_playback()
        engine.replay_last()

    snap = _build_snapshot(include_messages=False, transcript_path=preferred)
    return _make_result(f"Acción '{act}' ejecutada.", snap)


@mcp.tool(
    name="gravyvoz_update_config",
    title="Actualizar configuración de GravyVoz",
    description="Actualiza preferencias de auto-lectura, velocidad, voz y opciones de limpieza.",
    meta=APP_ONLY_META,
)
def gravyvoz_update_config(
    enabled: bool | None = None,
    engine: str | None = None,
    speed: float | None = None,
    volume: float | None = None,
    voice: str | None = None,
    edge_voice: str | None = None,
    edge_voice_en: str | None = None,
    max_chars: int | None = None,
    interrupt_on_new_prompt: bool | None = None,
    announce_code_blocks: bool | None = None,
    read_progress_updates: bool | None = None,
    floating_widget: bool | None = None,
    widget_only_in_antigravity: bool | None = None,
    auto_detect_language: bool | None = None,
    brief_mode: bool | None = None,
    brief_threshold_chars: int | None = None,
    pronunciation_enabled: bool | None = None,
    hotkeys_enabled: bool | None = None,
    completion_chime: bool | None = None,
    only_active_chat: bool | None = None,
) -> CallToolResult:
    cfg = load_config()
    if enabled is not None:
        cfg["enabled"] = bool(enabled)
        if not cfg["enabled"]:
            stop_playback()
            globals()["engine"].stop()
    if engine is not None:
        norm_engine = engine.strip().lower()
        if norm_engine not in VALID_ENGINES:
            return _make_result(
                f"Motor inválido: '{engine}'. Usa 'piper' o 'edge'.",
                _build_snapshot(include_messages=False),
                is_error=True,
            )
        cfg["engine"] = norm_engine
    if speed is not None:
        cfg["speed"] = max(0.5, min(2.5, float(speed)))
    if volume is not None:
        cfg["volume"] = max(0.0, min(1.5, float(volume)))
        globals()["engine"].set_volume(cfg["volume"])
    if voice is not None and voice.strip():
        cfg["voice"] = voice.strip()
    if edge_voice is not None and edge_voice.strip():
        cfg["edge_voice"] = edge_voice.strip()
    if edge_voice_en is not None and edge_voice_en.strip():
        cfg["edge_voice_en"] = edge_voice_en.strip()
    if max_chars is not None:
        cfg["max_chars"] = max(200, int(max_chars))
    if interrupt_on_new_prompt is not None:
        cfg["interrupt_on_new_prompt"] = bool(interrupt_on_new_prompt)
    if announce_code_blocks is not None:
        cfg["announce_code_blocks"] = bool(announce_code_blocks)
    if read_progress_updates is not None:
        cfg["read_progress_updates"] = bool(read_progress_updates)
    if floating_widget is not None:
        cfg["floating_widget"] = bool(floating_widget)
    if widget_only_in_antigravity is not None:
        cfg["widget_only_in_antigravity"] = bool(widget_only_in_antigravity)
    if auto_detect_language is not None:
        cfg["auto_detect_language"] = bool(auto_detect_language)
    if brief_mode is not None:
        cfg["brief_mode"] = bool(brief_mode)
    if brief_threshold_chars is not None:
        cfg["brief_threshold_chars"] = max(200, int(brief_threshold_chars))
    if pronunciation_enabled is not None:
        cfg["pronunciation_enabled"] = bool(pronunciation_enabled)
    if hotkeys_enabled is not None:
        cfg["hotkeys_enabled"] = bool(hotkeys_enabled)
    if completion_chime is not None:
        cfg["completion_chime"] = bool(completion_chime)
    if only_active_chat is not None:
        cfg["only_active_chat"] = bool(only_active_chat)

    save_config(cfg)
    if floating_widget is True:
        launch_floating_widget()
    elif floating_widget is False:
        close_floating_widget()
    snap = _build_snapshot(include_messages=False)
    return _make_result("Configuración actualizada.", snap)


@mcp.tool(
    name="gravyvoz_download_voice",
    title="Descargar voz Piper",
    description="Descarga un modelo de voz local de Piper en español a la carpeta models/.",
    meta=APP_ONLY_META,
)
def gravyvoz_download_voice(voice_name: str) -> CallToolResult:
    target_voice = (voice_name or "").strip()
    if not _VOICE_NAME_RE.match(target_voice):
        return _make_result(
            f"Nombre de voz inválido: '{target_voice}'.",
            _build_snapshot(include_messages=False),
            is_error=True,
        )

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    python_exe = get_python_exe(windowless=False)
    proc = subprocess.run(
        [
            str(python_exe),
            "-m",
            "piper_tts.download_voices",
            "--download-dir",
            str(MODELS_DIR),
            target_voice,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "Error desconocido").strip()
        append_log(f"gravyvoz_download_voice '{target_voice}' failed: {err}")
        return _make_result(
            f"No se pudo descargar '{target_voice}': {err}",
            _build_snapshot(include_messages=False),
            is_error=True,
        )

    cfg = load_config()
    cfg["voice"] = target_voice
    save_config(cfg)
    snap = _build_snapshot(include_messages=False)
    return _make_result(f"Voz '{target_voice}' descargada y activada.", snap)


@mcp.tool(
    name="gravyvoz_update_pronunciation",
    title="Actualizar diccionario de pronunciación",
    description="Guarda reglas personalizadas de pronunciación (término -> cómo leerlo en voz alta).",
    meta=APP_ONLY_META,
)
def gravyvoz_update_pronunciation(custom_map: dict[str, str]) -> CallToolResult:
    save_custom_pronunciations(custom_map or {})
    snap = _build_snapshot(include_messages=False)
    return _make_result("Diccionario de pronunciación actualizado.", snap)


def main() -> int:
    owns_ipc = engine.start_ipc_watcher()
    if load_config().get("floating_widget", True):
        launch_floating_widget()
    try:
        mcp.run(transport="stdio")
    except Exception as exc:
        append_log(f"mcp_server fatal error: {exc!r}")
        return 1
    finally:
        if owns_ipc:
            engine.stop_ipc_watcher()
            close_floating_widget()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
