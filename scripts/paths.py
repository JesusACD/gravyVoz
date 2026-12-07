from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path


def _resolve_plugin_root() -> Path:
    env_root = os.environ.get("PLUGIN_ROOT", "").strip()
    if env_root:
        return Path(env_root).resolve()
    return Path(__file__).resolve().parent.parent


def _resolve_plugin_data() -> Path:
    env_data = os.environ.get("PLUGIN_DATA", "").strip()
    if env_data:
        path = Path(env_data).resolve()
    else:
        path = Path.home() / ".gemini" / "antigravity" / "plugin_data" / "gravy-voz"
    path.mkdir(parents=True, exist_ok=True)
    return path


PLUGIN_ROOT: Path = _resolve_plugin_root()
PLUGIN_DATA: Path = _resolve_plugin_data()

MODELS_DIR: Path = PLUGIN_ROOT / "models"
EXTRA_MODELS_DIR: Path = PLUGIN_DATA / "models"
UI_DIST_HTML: Path = PLUGIN_ROOT / "ui" / "dist" / "app.html"
ANTIGRAVITY_BRAIN_DIR: Path = Path.home() / ".gemini" / "antigravity" / "brain"

CONFIG_FILE: Path = PLUGIN_DATA / "config.json"
PRONUNCIATION_FILE: Path = PLUGIN_DATA / "pronunciation.json"
STATE_FILE: Path = PLUGIN_DATA / "state.json"
LIVE_STATE_FILE: Path = PLUGIN_DATA / "live_state.json"
PID_FILE: Path = PLUGIN_DATA / "player.pid"
MCP_PID_FILE: Path = PLUGIN_DATA / "mcp_server.pid"
WIDGET_PID_FILE: Path = PLUGIN_DATA / "widget.pid"
INBOX_FILE: Path = PLUGIN_DATA / "inbox.json"
SPEECH_FILE: Path = PLUGIN_DATA / "last_speech.txt"
LOG_FILE: Path = PLUGIN_DATA / "gravy-voz.log"


def get_python_exe(windowless: bool = False) -> Path:
    exe_name = "pythonw.exe" if windowless else "python.exe"
    candidate = PLUGIN_ROOT / ".venv" / "Scripts" / exe_name
    if candidate.exists():
        return candidate
    if windowless:
        fallback = Path(sys.executable).with_name("pythonw.exe")
        if fallback.exists():
            return fallback
    return Path(sys.executable)


def find_voice_model(voice_name: str) -> Path | None:
    if not voice_name:
        return None
    direct = Path(voice_name)
    if direct.is_file():
        return direct

    filename = voice_name if voice_name.endswith(".onnx") else f"{voice_name}.onnx"
    for directory in (MODELS_DIR, EXTRA_MODELS_DIR):
        candidate = directory / filename
        if candidate.is_file():
            return candidate
    return None


def list_voice_models() -> list[str]:
    voices: list[str] = []
    seen: set[str] = set()
    for directory in (MODELS_DIR, EXTRA_MODELS_DIR):
        if not directory.is_dir():
            continue
        for model_file in sorted(directory.glob("*.onnx")):
            stem = model_file.stem
            if stem not in seen:
                seen.add(stem)
                voices.append(stem)
    return voices


def append_log(message: str) -> None:
    try:
        PLUGIN_DATA.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(f"[{timestamp}] {message}\n")
    except OSError:
        pass
