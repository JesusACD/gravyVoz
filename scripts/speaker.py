from __future__ import annotations

import argparse
import io
import os
import queue
import re
import sys
import threading
import wave
import winsound
from pathlib import Path

from piper_tts import PiperVoice, SynthesisConfig

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from config import load_config
from edge_tts_synth import synthesize_edge_wav_bytes
from paths import PID_FILE, append_log, find_voice_model, list_voice_models

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?;:])\s+|\n+")


def chunk_text(text: str, max_chunk_chars: int = 260) -> list[str]:
    """Split text into natural sentence chunks for low-latency streaming playback."""
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return []

    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(cleaned) if s.strip()]
    chunks: list[str] = []
    current = ""

    for sentence in sentences:
        if len(sentence) > max_chunk_chars:
            if current:
                chunks.append(current)
                current = ""
            words = sentence.split(" ")
            part = ""
            for word in words:
                candidate = f"{part} {word}".strip() if part else word
                if len(candidate) <= max_chunk_chars:
                    part = candidate
                else:
                    if part:
                        chunks.append(part)
                    part = word
            if part:
                chunks.append(part)
            continue

        candidate = f"{current} {sentence}".strip() if current else sentence
        if len(candidate) <= max_chunk_chars:
            current = candidate
        else:
            if current:
                chunks.append(current)
            current = sentence

    if current:
        chunks.append(current)
    return chunks


def _synthesize_wav_bytes(voice: PiperVoice, text: str, syn_config: SynthesisConfig) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        voice.synthesize_wav(text, wav_file, syn_config=syn_config)
    return buf.getvalue()


def speak_text(
    text: str,
    *,
    engine_name: str | None = None,
    voice_name: str | None = None,
    speed: float | None = None,
    volume: float | None = None,
) -> None:
    cfg = load_config()
    chosen_engine = str(engine_name or cfg.get("engine") or "piper").strip().lower()
    if chosen_engine not in ("piper", "edge"):
        chosen_engine = "piper"

    chosen_speed = float(speed if speed is not None else cfg["speed"])
    chosen_speed = max(0.5, min(2.5, chosen_speed))
    chosen_volume = float(volume if volume is not None else cfg.get("volume", 1.0))
    chosen_volume = max(0.0, min(1.5, chosen_volume))

    piper_fallback_voice = str(cfg.get("voice") or "es_MX-claude-high")
    chosen_voice = voice_name or (
        str(cfg.get("edge_voice") or "es-MX-DaliaNeural")
        if chosen_engine == "edge"
        else piper_fallback_voice
    )

    chunks = chunk_text(text)
    if not chunks:
        return

    loaded_piper: PiperVoice | None = None

    def _get_piper() -> PiperVoice:
        nonlocal loaded_piper
        if loaded_piper is not None:
            return loaded_piper
        target_name = piper_fallback_voice if chosen_engine == "edge" else chosen_voice
        model_path = find_voice_model(target_name)
        if model_path is None:
            available = list_voice_models()
            if available:
                model_path = find_voice_model(available[0])
                append_log(
                    f"Configured voice '{target_name}' not found; falling back to '{available[0]}'."
                )
            else:
                raise FileNotFoundError(
                    f"No Piper .onnx voice model found for '{target_name}'."
                )
        loaded_piper = PiperVoice.load(str(model_path))
        return loaded_piper

    syn_config = SynthesisConfig(length_scale=1.0 / chosen_speed, volume=chosen_volume)
    audio_queue: queue.Queue[bytes | Exception | None] = queue.Queue(maxsize=2)

    def _producer() -> None:
        try:
            for chunk in chunks:
                if chosen_engine == "edge":
                    try:
                        wav_bytes = synthesize_edge_wav_bytes(
                            chunk,
                            voice=chosen_voice,
                            speed=chosen_speed,
                            volume=chosen_volume,
                        )
                    except Exception as exc:
                        append_log(f"speaker.py Edge fallback to Piper: {exc!r}")
                        wav_bytes = _synthesize_wav_bytes(_get_piper(), chunk, syn_config)
                else:
                    wav_bytes = _synthesize_wav_bytes(_get_piper(), chunk, syn_config)
                audio_queue.put(wav_bytes)
        except Exception as exc:  # pragma: no cover
            audio_queue.put(exc)
        finally:
            audio_queue.put(None)

    worker = threading.Thread(target=_producer, daemon=True)
    worker.start()

    while True:
        item = audio_queue.get()
        if item is None:
            break
        if isinstance(item, Exception):
            raise item
        if item:
            winsound.PlaySound(item, winsound.SND_MEMORY)


def _write_pid_file(pid: int) -> None:
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(pid), encoding="utf-8")


def _cleanup_pid_file(my_pid: int) -> None:
    try:
        if PID_FILE.is_file() and PID_FILE.read_text(encoding="utf-8").strip() == str(my_pid):
            PID_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GravyVoz detached TTS player")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", help="Path to UTF-8 text file to read aloud")
    source.add_argument("--text", help="Direct text to read aloud")
    parser.add_argument("--engine", choices=["piper", "edge"], default=None, help="TTS engine")
    parser.add_argument("--voice", default=None, help="Voice model name")
    parser.add_argument("--speed", type=float, default=None, help="Speech speed multiplier")
    parser.add_argument("--volume", type=float, default=None, help="Volume multiplier (0.0 to 1.5)")
    args = parser.parse_args(argv)

    my_pid = os.getpid()
    _write_pid_file(my_pid)
    try:
        if args.file:
            text = Path(args.file).read_text(encoding="utf-8")
        else:
            text = args.text or ""
        speak_text(
            text,
            engine_name=args.engine,
            voice_name=args.voice,
            speed=args.speed,
            volume=args.volume,
        )
        return 0
    except Exception as exc:
        append_log(f"speaker.py failed: {exc!r}")
        return 1
    finally:
        _cleanup_pid_file(my_pid)


if __name__ == "__main__":
    raise SystemExit(main())
