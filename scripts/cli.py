from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from cleaner import clean_for_speech
from config import load_config, load_state, save_config
from edge_tts_synth import EDGE_SPANISH_VOICES
from lang_detect import EDGE_ENGLISH_VOICES
from paths import MODELS_DIR, SPEECH_FILE, find_voice_model, get_python_exe, list_voice_models
from process_ctl import (
    close_floating_widget,
    is_mcp_server_running,
    is_pid_running,
    is_widget_running,
    launch_floating_widget,
    send_mcp_command,
    spawn_speaker,
    stop_playback,
)
from speaker import speak_text
from transcript import extract_last_assistant_reply


def _parse_bool(value: str) -> bool:
    norm = value.strip().lower()
    if norm in ("1", "true", "on", "si", "sí", "yes"):
        return True
    if norm in ("0", "false", "off", "no"):
        return False
    raise argparse.ArgumentTypeError(f"Valor booleano inválido: {value}")


def _resolve_active_voice(cfg: dict) -> tuple[str, str]:
    engine_name = str(cfg.get("engine") or "piper")
    if engine_name == "edge":
        return "edge", str(cfg.get("edge_voice") or "es-MX-DaliaNeural")
    return "piper", str(cfg.get("voice") or "es_MX-claude-high")


def _cmd_stop(_: argparse.Namespace) -> int:
    sent = send_mcp_command({"action": "stop"})
    stopped = stop_playback()
    print("Reproducción detenida." if (sent or stopped) else "No había audio reproduciéndose.")
    return 0


def _cmd_pause(_: argparse.Namespace) -> int:
    if send_mcp_command({"action": "pause"}):
        print("Reproducción pausada.")
        return 0
    print(
        "El servidor MCP de GravyVoz no está activo para pausar; usa 'stop' para detener.",
        file=sys.stderr,
    )
    return 1


def _cmd_resume(_: argparse.Namespace) -> int:
    if send_mcp_command({"action": "resume"}):
        print("Reproducción reanudada.")
        return 0
    print("El servidor MCP de GravyVoz no está activo para reanudar.", file=sys.stderr)
    return 1


def _cmd_toggle(enabled: bool) -> int:
    cfg = load_config()
    cfg["enabled"] = enabled
    save_config(cfg)
    if not enabled:
        send_mcp_command({"action": "stop"})
        stop_playback()
    print("GravyVoz activado." if enabled else "GravyVoz desactivado (lectura automática en pausa).")
    return 0


def _cmd_status(_: argparse.Namespace) -> int:
    cfg = load_config()
    state = load_state()
    status = {
        "enabled": cfg["enabled"],
        "engine": cfg["engine"],
        "voice": cfg["voice"],
        "edge_voice": cfg["edge_voice"],
        "edge_voice_en": cfg["edge_voice_en"],
        "auto_detect_language": cfg["auto_detect_language"],
        "brief_mode": cfg["brief_mode"],
        "brief_threshold_chars": cfg["brief_threshold_chars"],
        "pronunciation_enabled": cfg["pronunciation_enabled"],
        "hotkeys_enabled": cfg["hotkeys_enabled"],
        "completion_chime": cfg["completion_chime"],
        "only_active_chat": cfg["only_active_chat"],
        "voice_installed": find_voice_model(cfg["voice"]) is not None,
        "speed": cfg["speed"],
        "volume": cfg["volume"],
        "max_chars": cfg["max_chars"],
        "interrupt_on_new_prompt": cfg["interrupt_on_new_prompt"],
        "announce_code_blocks": cfg["announce_code_blocks"],
        "read_progress_updates": cfg["read_progress_updates"],
        "floating_widget": cfg["floating_widget"],
        "widget_only_in_antigravity": cfg["widget_only_in_antigravity"],
        "playing": is_pid_running(),
        "mcp_server_running": is_mcp_server_running(),
        "widget_running": is_widget_running(),
        "available_voices": list_voice_models(),
        "last_spoken_step": state.get("last_spoken_step", -1),
    }
    print(json.dumps(status, ensure_ascii=False, indent=2))
    return 0


def _cmd_replay(_: argparse.Namespace) -> int:
    if send_mcp_command({"action": "replay"}):
        print("Repitiendo el último mensaje.")
        return 0

    cfg = load_config()
    text = ""
    if SPEECH_FILE.is_file():
        text = SPEECH_FILE.read_text(encoding="utf-8").strip()

    if not text:
        state = load_state()
        transcript_path = str(state.get("last_transcript_path") or "")
        extracted = extract_last_assistant_reply(transcript_path)
        if extracted:
            text = clean_for_speech(
                extracted[1],
                max_chars=int(cfg["max_chars"]),
                announce_code_blocks=bool(cfg["announce_code_blocks"]),
            )

    if not text:
        print("No hay ningún mensaje previo para repetir.", file=sys.stderr)
        return 1

    engine_name, voice_name = _resolve_active_voice(cfg)
    spawn_speaker(text, engine=engine_name, voice=voice_name, speed=cfg["speed"])
    print("Repitiendo el último mensaje.")
    return 0


def _cmd_speak(args: argparse.Namespace) -> int:
    cfg = load_config()
    raw_text = " ".join(args.text).strip()
    if not raw_text:
        print("Debes proporcionar texto para leer.", file=sys.stderr)
        return 1

    cleaned = clean_for_speech(
        raw_text,
        max_chars=int(cfg["max_chars"]),
        announce_code_blocks=bool(cfg["announce_code_blocks"]),
    )
    if not cleaned:
        print("El texto quedó vacío después de limpiar el formato.", file=sys.stderr)
        return 1

    engine_name, voice_name = _resolve_active_voice(cfg)
    if args.sync:
        send_mcp_command({"action": "stop"})
        stop_playback()
        speak_text(cleaned, engine_name=engine_name, voice_name=voice_name, speed=cfg["speed"])
    else:
        sent = send_mcp_command(
            {
                "action": "speak",
                "text": cleaned,
                "engine": engine_name,
                "voice": voice_name,
                "speed": cfg["speed"],
            }
        )
        if not sent:
            spawn_speaker(cleaned, engine=engine_name, voice=voice_name, speed=cfg["speed"])
    return 0


def _cmd_config(args: argparse.Namespace) -> int:
    cfg = load_config()
    changed = False

    if args.engine is not None:
        cfg["engine"] = args.engine
        changed = True
    if args.voice is not None:
        cfg["voice"] = args.voice
        changed = True
    if args.edge_voice is not None:
        cfg["edge_voice"] = args.edge_voice
        changed = True
    if args.edge_voice_en is not None:
        cfg["edge_voice_en"] = args.edge_voice_en
        changed = True
    if args.auto_lang is not None:
        cfg["auto_detect_language"] = args.auto_lang
        changed = True
    if args.brief is not None:
        cfg["brief_mode"] = args.brief
        changed = True
    if args.pronunciation is not None:
        cfg["pronunciation_enabled"] = args.pronunciation
        changed = True
    if args.hotkeys is not None:
        cfg["hotkeys_enabled"] = args.hotkeys
        changed = True
    if args.chime is not None:
        cfg["completion_chime"] = args.chime
        changed = True
    if args.only_active_chat is not None:
        cfg["only_active_chat"] = args.only_active_chat
        changed = True
    if args.speed is not None:
        cfg["speed"] = max(0.5, min(2.5, float(args.speed)))
        changed = True
    if args.volume is not None:
        raw_vol = float(args.volume)
        if raw_vol > 1.5:
            raw_vol = raw_vol / 100.0
        cfg["volume"] = max(0.0, min(1.5, raw_vol))
        changed = True
    if args.max_chars is not None:
        cfg["max_chars"] = max(200, int(args.max_chars))
        changed = True
    if args.interrupt is not None:
        cfg["interrupt_on_new_prompt"] = args.interrupt
        changed = True
    if args.announce_code is not None:
        cfg["announce_code_blocks"] = args.announce_code
        changed = True
    if args.progress_updates is not None:
        cfg["read_progress_updates"] = args.progress_updates
        changed = True
    if args.floating_widget is not None:
        cfg["floating_widget"] = args.floating_widget
        changed = True
    if args.only_in_antigravity is not None:
        cfg["widget_only_in_antigravity"] = args.only_in_antigravity
        changed = True

    if changed:
        save_config(cfg)
    if args.volume is not None:
        send_mcp_command({"action": "set_volume", "volume": cfg["volume"]})
    if args.floating_widget is True:
        launch_floating_widget()
    elif args.floating_widget is False:
        close_floating_widget()
    print(json.dumps(load_config(), ensure_ascii=False, indent=2))
    return 0


def _cmd_widget(args: argparse.Namespace) -> int:
    action = args.action
    if action == "toggle":
        action = "hide" if is_widget_running() else "show"

    if action == "show":
        launched = launch_floating_widget()
        print("Botón flotante iniciado." if launched else "El botón flotante ya estaba abierto.")
    else:
        closed = close_floating_widget()
        print("Botón flotante cerrado." if closed else "El botón flotante no estaba abierto.")
    return 0


def _cmd_voices(args: argparse.Namespace) -> int:
    if args.download:
        MODELS_DIR.mkdir(parents=True, exist_ok=True)
        python_exe = get_python_exe(windowless=False)
        proc = subprocess.run(
            [
                str(python_exe),
                "-m",
                "piper_tts.download_voices",
                "--download-dir",
                str(MODELS_DIR),
                args.download,
            ],
            check=False,
        )
        if proc.returncode != 0:
            return proc.returncode
        print(f"Voz '{args.download}' descargada en {MODELS_DIR}.")
        return 0

    if args.engine == "edge":
        for item in EDGE_SPANISH_VOICES:
            print(f"{item['id']} — {item['label']}")
        return 0
    if args.engine == "edge-en":
        for item in EDGE_ENGLISH_VOICES:
            print(f"{item['id']} — {item['label']}")
        return 0

    voices = list_voice_models()
    if not voices:
        print("No hay voces descargadas en models/.")
        return 0
    for voice in voices:
        print(voice)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gravy-voz", description="Control CLI para GravyVoz")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("stop", help="Detiene la reproducción actual de inmediato").set_defaults(func=_cmd_stop)
    sub.add_parser("pause", help="Pausa la reproducción actual").set_defaults(func=_cmd_pause)
    sub.add_parser("resume", help="Reanuda la reproducción pausada").set_defaults(func=_cmd_resume)
    sub.add_parser("on", help="Activa la lectura automática").set_defaults(func=lambda _: _cmd_toggle(True))
    sub.add_parser("off", help="Desactiva la lectura automática").set_defaults(func=lambda _: _cmd_toggle(False))
    sub.add_parser("status", help="Muestra el estado y configuración actual").set_defaults(func=_cmd_status)
    sub.add_parser("replay", help="Repite el último mensaje leído").set_defaults(func=_cmd_replay)

    speak_p = sub.add_parser("speak", help="Lee un texto inmediatamente")
    speak_p.add_argument("--sync", action="store_true", help="Espera a que termine de hablar")
    speak_p.add_argument("text", nargs="+", help="Texto a leer en voz alta")
    speak_p.set_defaults(func=_cmd_speak)

    cfg_p = sub.add_parser("config", help="Actualiza preferencias de GravyVoz")
    cfg_p.add_argument("--engine", choices=["piper", "edge"], default=None, help="Motor TTS (piper o edge)")
    cfg_p.add_argument("--voice", default=None, help="Nombre del modelo de voz Piper (.onnx)")
    cfg_p.add_argument("--edge-voice", default=None, help="Nombre de la voz neural de Edge TTS (español)")
    cfg_p.add_argument("--edge-voice-en", default=None, help="Nombre de la voz neural de Edge TTS (inglés)")
    cfg_p.add_argument("--auto-lang", type=_parse_bool, default=None, help="Detectar idioma ES/EN automáticamente (true/false)")
    cfg_p.add_argument("--brief", type=_parse_bool, default=None, help="Activar modo resumen breve para respuestas largas (true/false)")
    cfg_p.add_argument("--pronunciation", type=_parse_bool, default=None, help="Activar diccionario técnico de pronunciación (true/false)")
    cfg_p.add_argument("--hotkeys", type=_parse_bool, default=None, help="Activar atajos globales de teclado (true/false)")
    cfg_p.add_argument("--chime", type=_parse_bool, default=None, help="Reproducir timbre suave al terminar tareas (true/false)")
    cfg_p.add_argument("--only-active-chat", type=_parse_bool, default=None, help="Leer automáticamente solo el chat activo (true/false)")
    cfg_p.add_argument("--speed", type=float, default=None, help="Velocidad de lectura (0.5 a 2.5)")
    cfg_p.add_argument("--volume", type=float, default=None, help="Volumen (0.0 a 1.5, o porcentaje 0 a 150)")
    cfg_p.add_argument("--max-chars", type=int, default=None, help="Máximo de caracteres por respuesta")
    cfg_p.add_argument("--interrupt", type=_parse_bool, default=None, help="Interrumpir al enviar nuevo prompt (true/false)")
    cfg_p.add_argument("--announce-code", type=_parse_bool, default=None, help="Anunciar bloques de código (true/false)")
    cfg_p.add_argument("--progress-updates", type=_parse_bool, default=None, help="Leer avances intermedios (true/false)")
    cfg_p.add_argument("--floating-widget", type=_parse_bool, default=None, help="Mostrar botón flotante siempre visible (true/false)")
    cfg_p.add_argument("--only-in-antigravity", type=_parse_bool, default=None, help="Mostrar el botón flotante solo cuando Antigravity está activo (true/false)")
    cfg_p.set_defaults(func=_cmd_config)

    widget_p = sub.add_parser("widget", help="Muestra, oculta o alterna el botón flotante de GravyVoz")
    widget_p.add_argument("action", nargs="?", choices=["show", "hide", "toggle"], default="show")
    widget_p.set_defaults(func=_cmd_widget)

    voices_p = sub.add_parser("voices", help="Lista o descarga voces de Piper o lista voces Edge TTS")
    voices_p.add_argument("--engine", choices=["piper", "edge", "edge-en"], default="piper", help="Motor a listar (piper, edge o edge-en)")
    voices_p.add_argument("--download", default=None, help="Nombre de voz Piper a descargar (ej. es_ES-davefx-medium)")
    voices_p.set_defaults(func=_cmd_voices)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
