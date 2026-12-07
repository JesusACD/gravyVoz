from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from paths import CONFIG_FILE, PLUGIN_DATA, STATE_FILE

VALID_ENGINES = ("piper", "edge")

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "engine": "piper",
    "voice": "es_MX-claude-high",
    "edge_voice": "es-MX-DaliaNeural",
    "edge_voice_en": "en-US-AndrewNeural",
    "piper_voice_en": "",
    "auto_detect_language": True,
    "speed": 1.1,
    "volume": 1.0,
    "max_chars": 3500,
    "brief_mode": False,
    "brief_threshold_chars": 600,
    "pronunciation_enabled": True,
    "hotkeys_enabled": True,
    "completion_chime": True,
    "only_active_chat": False,
    "interrupt_on_new_prompt": True,
    "announce_code_blocks": True,
    "read_progress_updates": True,
    "floating_widget": True,
    "widget_only_in_antigravity": True,
    "widget_collapsed": False,
    "widget_offset_right": 24,
    "widget_offset_bottom": 76,
    "widget_x": None,
    "widget_y": None,
}

DEFAULT_STATE: dict[str, Any] = {
    "last_conversation_id": "",
    "focused_conversation_id": "",
    "focused_transcript_path": "",
    "last_spoken_step": -1,
    "spoken_steps": {},
    "last_user_input": "",
    "last_transcript_path": "",
}


def _load_json(path: Path, defaults: dict[str, Any]) -> dict[str, Any]:
    merged = dict(defaults)
    if not path.is_file():
        return merged
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        if isinstance(data, dict):
            merged.update(data)
    except (OSError, ValueError):
        pass
    return merged


def _save_json(path: Path, data: dict[str, Any]) -> None:
    PLUGIN_DATA.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    tmp_path.write_text(payload, encoding="utf-8")
    tmp_path.replace(path)


def load_config() -> dict[str, Any]:
    cfg = _load_json(CONFIG_FILE, DEFAULT_CONFIG)
    cfg["enabled"] = bool(cfg.get("enabled", True))
    engine = str(cfg.get("engine") or DEFAULT_CONFIG["engine"]).strip().lower()
    cfg["engine"] = engine if engine in VALID_ENGINES else DEFAULT_CONFIG["engine"]
    cfg["voice"] = str(cfg.get("voice") or DEFAULT_CONFIG["voice"])
    cfg["edge_voice"] = str(cfg.get("edge_voice") or DEFAULT_CONFIG["edge_voice"])
    cfg["edge_voice_en"] = str(cfg.get("edge_voice_en") or DEFAULT_CONFIG["edge_voice_en"])
    cfg["piper_voice_en"] = str(cfg.get("piper_voice_en") or "")
    cfg["auto_detect_language"] = bool(cfg.get("auto_detect_language", True))
    try:
        cfg["speed"] = max(0.5, min(2.5, float(cfg.get("speed", DEFAULT_CONFIG["speed"]))))
    except (TypeError, ValueError):
        cfg["speed"] = DEFAULT_CONFIG["speed"]
    try:
        cfg["volume"] = max(0.0, min(1.5, float(cfg.get("volume", DEFAULT_CONFIG["volume"]))))
    except (TypeError, ValueError):
        cfg["volume"] = DEFAULT_CONFIG["volume"]
    try:
        cfg["max_chars"] = max(200, int(cfg.get("max_chars", DEFAULT_CONFIG["max_chars"])))
    except (TypeError, ValueError):
        cfg["max_chars"] = DEFAULT_CONFIG["max_chars"]
    cfg["brief_mode"] = bool(cfg.get("brief_mode", False))
    try:
        cfg["brief_threshold_chars"] = max(
            200, int(cfg.get("brief_threshold_chars", DEFAULT_CONFIG["brief_threshold_chars"]))
        )
    except (TypeError, ValueError):
        cfg["brief_threshold_chars"] = DEFAULT_CONFIG["brief_threshold_chars"]
    cfg["pronunciation_enabled"] = bool(cfg.get("pronunciation_enabled", True))
    cfg["hotkeys_enabled"] = bool(cfg.get("hotkeys_enabled", True))
    cfg["completion_chime"] = bool(cfg.get("completion_chime", True))
    cfg["only_active_chat"] = bool(cfg.get("only_active_chat", False))
    cfg["interrupt_on_new_prompt"] = bool(cfg.get("interrupt_on_new_prompt", True))
    cfg["announce_code_blocks"] = bool(cfg.get("announce_code_blocks", True))
    cfg["read_progress_updates"] = bool(cfg.get("read_progress_updates", True))
    cfg["floating_widget"] = bool(cfg.get("floating_widget", True))
    cfg["widget_only_in_antigravity"] = bool(cfg.get("widget_only_in_antigravity", True))
    cfg["widget_collapsed"] = bool(cfg.get("widget_collapsed", False))
    for off_key, default_off in (("widget_offset_right", 24), ("widget_offset_bottom", 76)):
        try:
            cfg[off_key] = max(0, int(cfg.get(off_key, default_off)))
        except (TypeError, ValueError):
            cfg[off_key] = default_off
    for coord_key in ("widget_x", "widget_y"):
        raw_val = cfg.get(coord_key)
        if raw_val is None:
            cfg[coord_key] = None
        else:
            try:
                cfg[coord_key] = int(raw_val)
            except (TypeError, ValueError):
                cfg[coord_key] = None
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    clean = dict(DEFAULT_CONFIG)
    clean.update(cfg)
    _save_json(CONFIG_FILE, clean)


def load_state() -> dict[str, Any]:
    return _load_json(STATE_FILE, DEFAULT_STATE)


def save_state(state: dict[str, Any]) -> None:
    clean = dict(DEFAULT_STATE)
    clean.update(state)
    _save_json(STATE_FILE, clean)
