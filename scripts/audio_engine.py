from __future__ import annotations

import atexit
from concurrent.futures import Future, ThreadPoolExecutor
import json
import os
import threading
import time
from typing import Any

import numpy as np
import sounddevice as sd
from piper_tts import PiperVoice, SynthesisConfig

from cleaner import clean_for_speech, clean_for_speech_segments
from config import load_config, load_state, save_state
from edge_tts_synth import synthesize_edge_pcm
from lang_detect import detect_language
from paths import (
    INBOX_FILE,
    LIVE_STATE_FILE,
    MCP_PID_FILE,
    SPEECH_FILE,
    append_log,
    find_voice_model,
    list_voice_models,
)
from pronunciation import apply_pronunciation
from process_ctl import is_pid_running
from speaker import chunk_text
from transcript import (
    extract_last_assistant_reply,
    list_assistant_messages,
    resolve_active_transcript_path,
)

_MAX_QUEUED_CHUNKS = 20


def estimate_active_word_index(text: str, progress: float) -> int:
    words = text.split()
    if not words:
        return -1
    clamped = max(0.0, min(1.0, float(progress)))
    weights: list[int] = []
    for word in words:
        w = len(word) + 2
        if word.endswith((",", ";", ":")):
            w += 3
        elif word.endswith((".", "!", "?", "…")):
            w += 5
        weights.append(w)

    total = sum(weights)
    if total <= 0:
        return 0
    target = clamped * total
    acc = 0
    for idx, w in enumerate(weights):
        acc += w
        if target <= acc:
            return idx
    return len(words) - 1


def _expand_segments_to_chunks(
    text: str,
    segments: list[dict[str, str]] | None,
) -> tuple[list[str], list[str]]:
    if segments:
        out_chunks: list[str] = []
        out_sections: list[str] = []
        for seg in segments:
            if not isinstance(seg, dict):
                continue
            seg_text = str(seg.get("text") or "").strip()
            seg_section = str(seg.get("section") or "").strip()
            for part in chunk_text(seg_text):
                out_chunks.append(part)
                out_sections.append(seg_section)
        if out_chunks:
            return out_chunks, out_sections

    plain_chunks = chunk_text(text)
    return plain_chunks, [""] * len(plain_chunks)


def _build_chime_pcm(kind: str = "done", volume: float = 1.0, sample_rate: int = 24000) -> np.ndarray:
    """Synthesize a soft two-tone notification chime in memory (float32 mono)."""
    gain = max(0.0, min(1.5, float(volume))) * (0.16 if kind == "done" else 0.12)
    if gain <= 0.001:
        return np.empty(0, dtype=np.float32)

    notes = [(523.25, 0.085), (659.25, 0.14)] if kind == "done" else [(392.0, 0.095), (523.25, 0.13)]
    parts: list[np.ndarray] = []
    for freq, dur in notes:
        n = int(sample_rate * dur)
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        wave_arr = np.sin(2.0 * np.pi * freq * t, dtype=np.float32)
        # Smooth Hann-like attack & release envelope so there is zero click
        env = np.ones(n, dtype=np.float32)
        fade_in = min(n // 4, int(sample_rate * 0.012))
        fade_out = min(n // 2, int(sample_rate * 0.045))
        if fade_in > 0:
            env[:fade_in] = np.linspace(0.0, 1.0, fade_in, dtype=np.float32)
        if fade_out > 0:
            env[-fade_out:] = np.linspace(1.0, 0.0, fade_out, dtype=np.float32)
        parts.append((wave_arr * env * gain).astype(np.float32))
    return np.concatenate(parts)


class AudioEngine:
    """Thread-safe streaming TTS engine (Piper local + Edge TTS) with Pause/Resume/Stop/Skip."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._voice_cache: dict[tuple[str, float], PiperVoice] = {}

        self._status: str = "idle"  # idle | playing | paused
        self._chunks: list[str] = []
        self._chunk_sections: list[str] = []
        self._chunk_index: int = 0
        self._total_chunks: int = 0
        self._chunk_progress: float = 0.0
        self._current_text: str = ""
        self._current_section: str = ""
        self._active_engine: str = "piper"
        self._active_voice: str = ""
        self._active_lang: str = "es"
        self._active_speed: float = 1.1
        self._volume: float = float(load_config().get("volume", 1.0))
        self._meta: dict[str, Any] = {}
        self._last_error: str = ""

        self._generation: int = 0
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._wake_event = threading.Event()
        self._seek_target: int | None = None
        self._play_thread: threading.Thread | None = None

        self._ipc_stop = threading.Event()
        self._ipc_thread: threading.Thread | None = None
        self._last_inbox_id: Any = None

    def _persist_live_state(self) -> None:
        try:
            snapshot = self.get_state()
            LIVE_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = LIVE_STATE_FILE.with_suffix(".tmp")
            tmp_path.write_text(
                json.dumps(snapshot, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            tmp_path.replace(LIVE_STATE_FILE)
        except OSError:
            pass

    def _load_voice(self, voice_name: str) -> tuple[str, PiperVoice]:
        model_path = find_voice_model(voice_name)
        chosen_name = voice_name
        if model_path is None:
            available = list_voice_models()
            if not available:
                raise FileNotFoundError(
                    f"No se encontró ningún modelo de voz Piper (.onnx) para '{voice_name}'."
                )
            chosen_name = available[0]
            model_path = find_voice_model(chosen_name)
            if model_path is None:
                raise FileNotFoundError(f"No se pudo cargar la voz '{chosen_name}'.")

        mtime = model_path.stat().st_mtime
        cache_key = (str(model_path), mtime)
        with self._lock:
            cached = self._voice_cache.get(cache_key)
            if cached is not None:
                return chosen_name, cached

        loaded = PiperVoice.load(str(model_path))
        with self._lock:
            self._voice_cache.clear()
            self._voice_cache[cache_key] = loaded
        return chosen_name, loaded

    def _synthesize_piper_chunk(
        self, voice: PiperVoice, text: str, speed: float
    ) -> tuple[int, np.ndarray]:
        syn_cfg = SynthesisConfig(length_scale=1.0 / max(0.5, min(2.5, speed)))
        arrays: list[np.ndarray] = []
        sample_rate = 22050
        for chunk in voice.synthesize(text, syn_config=syn_cfg):
            sample_rate = int(chunk.sample_rate)
            arr = np.asarray(chunk.audio_float_array, dtype=np.float32)
            if arr.size > 0:
                arrays.append(arr)
        if not arrays:
            return sample_rate, np.empty(0, dtype=np.float32)
        return sample_rate, np.concatenate(arrays)

    def _resolve_voice_for_lang(
        self,
        engine_name: str,
        default_voice: str,
        lang: str,
        cfg: dict[str, Any],
    ) -> str:
        if lang != "en":
            return default_voice
        if engine_name == "edge":
            return str(cfg.get("edge_voice_en") or "en-US-AndrewNeural")
        en_piper = str(cfg.get("piper_voice_en") or "").strip()
        if en_piper and find_voice_model(en_piper) is not None:
            return en_piper
        for installed in list_voice_models():
            if installed.lower().startswith("en_"):
                return installed
        return default_voice

    def _synthesize_chunk(
        self,
        engine_name: str,
        piper_voice: PiperVoice | None,
        piper_fallback_name: str,
        voice_name: str,
        text: str,
        speed: float,
        gen: int,
    ) -> tuple[int, np.ndarray, str]:
        cfg = load_config()
        lang = detect_language(text) if cfg.get("auto_detect_language", True) else "es"
        spoken_text = (
            apply_pronunciation(text, lang=lang)
            if cfg.get("pronunciation_enabled", True)
            else text
        )
        target_voice = self._resolve_voice_for_lang(engine_name, voice_name, lang, cfg)

        if engine_name == "edge":
            try:
                sr, pcm = synthesize_edge_pcm(spoken_text, voice=target_voice, speed=speed)
                return sr, pcm, lang
            except Exception as exc:
                append_log(f"Edge TTS fallback to Piper ({target_voice}): {exc!r}")
                with self._lock:
                    if gen == self._generation:
                        self._last_error = "Edge TTS sin conexión; usando Piper local."
                if piper_voice is None:
                    _, piper_voice = self._load_voice(piper_fallback_name)
                sr, pcm = self._synthesize_piper_chunk(piper_voice, spoken_text, speed)
                return sr, pcm, lang

        active_piper = piper_voice
        if active_piper is None or target_voice != voice_name:
            _, active_piper = self._load_voice(target_voice)
        sr, pcm = self._synthesize_piper_chunk(active_piper, spoken_text, speed)
        return sr, pcm, lang

    def _stop_current_thread_locked(self) -> threading.Thread | None:
        self._generation += 1
        self._stop_event.set()
        self._pause_event.clear()
        self._wake_event.set()
        return self._play_thread

    def play_text(
        self,
        text: str,
        *,
        engine: str | None = None,
        voice: str | None = None,
        speed: float | None = None,
        meta: dict[str, Any] | None = None,
        segments: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        chunks, sections = _expand_segments_to_chunks(text, segments)
        if not chunks:
            return self.stop()

        cfg = load_config()
        chosen_engine = str(engine or cfg.get("engine") or "piper").strip().lower()
        if chosen_engine not in ("piper", "edge"):
            chosen_engine = "piper"

        if chosen_engine == "edge":
            chosen_voice = voice or str(cfg.get("edge_voice") or "es-MX-DaliaNeural")
        else:
            chosen_voice = voice or str(cfg.get("voice") or "es_MX-claude-high")

        chosen_speed = max(
            0.5, min(2.5, float(speed if speed is not None else cfg.get("speed", 1.1)))
        )
        chosen_volume = max(0.0, min(1.5, float(cfg.get("volume", 1.0))))

        try:
            SPEECH_FILE.parent.mkdir(parents=True, exist_ok=True)
            SPEECH_FILE.write_text(text, encoding="utf-8")
        except OSError:
            pass

        with self._lock:
            prev_thread = self._stop_current_thread_locked()

        if (
            prev_thread is not None
            and prev_thread.is_alive()
            and prev_thread is not threading.current_thread()
        ):
            prev_thread.join(timeout=1.5)

        with self._lock:
            gen = self._generation
            self._stop_event.clear()
            self._pause_event.clear()
            self._wake_event.clear()
            self._seek_target = None

            self._status = "playing"
            self._chunks = list(chunks)
            self._chunk_sections = list(sections)
            self._chunk_index = 0
            self._total_chunks = len(self._chunks)
            self._chunk_progress = 0.0
            self._current_text = self._chunks[0]
            self._current_section = self._chunk_sections[0] if self._chunk_sections else ""
            self._active_engine = chosen_engine
            self._active_voice = chosen_voice
            self._active_speed = chosen_speed
            self._volume = chosen_volume
            self._meta = dict(meta or {})
            self._last_error = ""

            worker = threading.Thread(
                target=self._playback_loop,
                args=(
                    gen,
                    chosen_engine,
                    chosen_voice,
                    str(cfg.get("voice") or "es_MX-claude-high"),
                    chosen_speed,
                ),
                daemon=True,
                name=f"gravyvoz-play-{gen}",
            )
            self._play_thread = worker
            worker.start()

        self._persist_live_state()
        return self.get_state()

    def enqueue_or_play(
        self,
        text: str,
        *,
        engine: str | None = None,
        voice: str | None = None,
        speed: float | None = None,
        meta: dict[str, Any] | None = None,
        segments: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Append chunks to active same-conversation playback, or start playing if idle."""
        new_chunks, new_sections = _expand_segments_to_chunks(text, segments)
        if not new_chunks:
            return self.get_state()

        incoming_conv = str((meta or {}).get("conversation_id") or "")
        with self._lock:
            active_conv = str(self._meta.get("conversation_id") or "")
            same_conv = not incoming_conv or not active_conv or incoming_conv == active_conv
            is_active = (
                self._status in ("playing", "paused")
                and self._play_thread is not None
                and self._play_thread.is_alive()
                and same_conv
            )
            if is_active:
                remaining_capacity = max(0, _MAX_QUEUED_CHUNKS - len(self._chunks))
                if remaining_capacity > 0:
                    added_chunks = new_chunks[:remaining_capacity]
                    added_sections = new_sections[:remaining_capacity]
                    self._chunks.extend(added_chunks)
                    self._chunk_sections.extend(added_sections)
                    self._total_chunks = len(self._chunks)
                    if meta:
                        self._meta.update(meta)
                self._persist_live_state()
                return self.get_state()

        return self.play_text(
            text,
            engine=engine,
            voice=voice,
            speed=speed,
            meta=meta,
            segments=segments,
        )

    def _playback_loop(
        self,
        gen: int,
        engine_name: str,
        voice_name: str,
        piper_fallback_name: str,
        speed: float,
    ) -> None:
        executor: ThreadPoolExecutor | None = None
        prefetch_idx: int | None = None
        prefetch_future: Future[tuple[int, np.ndarray]] | None = None

        try:
            piper_voice: PiperVoice | None = None
            if engine_name == "piper":
                resolved_name, piper_voice = self._load_voice(voice_name)
                with self._lock:
                    if gen != self._generation:
                        return
                    self._active_voice = resolved_name
            else:
                executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gravyvoz-edge")

            idx = 0
            while True:
                if self._stop_event.is_set():
                    return

                with self._lock:
                    if gen != self._generation:
                        return
                    if self._seek_target is not None:
                        if self._chunks:
                            idx = max(0, min(len(self._chunks) - 1, self._seek_target))
                        self._seek_target = None
                    if idx >= len(self._chunks):
                        break
                    chunk_text_item = self._chunks[idx]
                    self._chunk_index = idx
                    self._total_chunks = len(self._chunks)
                    self._chunk_progress = 0.0
                    self._current_text = chunk_text_item
                    self._current_section = (
                        self._chunk_sections[idx] if idx < len(self._chunk_sections) else ""
                    )
                    next_exists = idx + 1 < len(self._chunks)
                    next_text = self._chunks[idx + 1] if next_exists else ""

                self._persist_live_state()

                if prefetch_future is not None and prefetch_idx == idx:
                    sample_rate, pcm, chunk_lang = prefetch_future.result()
                    prefetch_future = None
                    prefetch_idx = None
                else:
                    sample_rate, pcm, chunk_lang = self._synthesize_chunk(
                        engine_name,
                        piper_voice,
                        piper_fallback_name,
                        voice_name,
                        chunk_text_item,
                        speed,
                        gen,
                    )

                with self._lock:
                    if gen == self._generation:
                        self._active_lang = chunk_lang
                self._persist_live_state()

                if executor is not None and next_exists and not self._stop_event.is_set():
                    prefetch_idx = idx + 1
                    prefetch_future = executor.submit(
                        self._synthesize_chunk,
                        engine_name,
                        piper_voice,
                        piper_fallback_name,
                        voice_name,
                        next_text,
                        speed,
                        gen,
                    )

                if pcm.size == 0:
                    idx += 1
                    continue

                slice_frames = max(256, int(sample_rate * 0.04))
                offset = 0
                total_frames = pcm.shape[0]
                stream: sd.OutputStream | None = None
                last_persist = time.monotonic()

                try:
                    while offset < total_frames:
                        if self._stop_event.is_set():
                            return

                        with self._lock:
                            if gen != self._generation:
                                return
                            if self._seek_target is not None:
                                break

                        if self._pause_event.is_set():
                            if stream is not None:
                                try:
                                    stream.stop()
                                    stream.close()
                                except Exception:
                                    pass
                                stream = None

                            while self._pause_event.is_set() and not self._stop_event.is_set():
                                self._wake_event.wait(timeout=0.2)
                                self._wake_event.clear()
                                with self._lock:
                                    if self._seek_target is not None:
                                        break
                            if self._stop_event.is_set():
                                return
                            with self._lock:
                                if self._seek_target is not None:
                                    break
                            continue

                        if stream is None:
                            stream = sd.OutputStream(
                                samplerate=sample_rate,
                                channels=1,
                                dtype="float32",
                            )
                            stream.start()

                        end = min(total_frames, offset + slice_frames)
                        with self._lock:
                            gain = self._volume
                        block = np.clip(pcm[offset:end] * gain, -1.0, 1.0).astype(
                            np.float32, copy=False
                        ).reshape(-1, 1)
                        stream.write(block)
                        offset = end
                        with self._lock:
                            if gen == self._generation:
                                self._chunk_progress = min(1.0, offset / total_frames)
                        now = time.monotonic()
                        if now - last_persist >= 0.12:
                            last_persist = now
                            self._persist_live_state()
                finally:
                    if stream is not None:
                        try:
                            stream.stop()
                            stream.close()
                        except Exception:
                            pass

                with self._lock:
                    if gen != self._generation:
                        return
                    if self._seek_target is not None:
                        if self._chunks:
                            idx = max(0, min(len(self._chunks) - 1, self._seek_target))
                        self._seek_target = None
                        continue

                idx += 1

            with self._lock:
                if gen == self._generation:
                    self._status = "idle"
                    self._chunk_index = 0
                    self._total_chunks = 0
                    self._chunk_progress = 0.0
                    self._current_text = ""
                    self._current_section = ""
            self._persist_live_state()
        except Exception as exc:
            append_log(f"AudioEngine playback error: {exc!r}")
            with self._lock:
                if gen == self._generation:
                    self._status = "idle"
                    self._chunk_progress = 0.0
                    self._last_error = str(exc)
            self._persist_live_state()
        finally:
            if executor is not None:
                executor.shutdown(wait=False, cancel_futures=True)

    def pause(self) -> dict[str, Any]:
        with self._lock:
            if self._status == "playing":
                self._pause_event.set()
                self._status = "paused"
                self._wake_event.set()
        self._persist_live_state()
        return self.get_state()

    def resume(self) -> dict[str, Any]:
        with self._lock:
            if self._status == "paused":
                self._pause_event.clear()
                self._status = "playing"
                self._wake_event.set()
        self._persist_live_state()
        return self.get_state()

    def toggle_pause(self) -> dict[str, Any]:
        with self._lock:
            if self._status == "playing":
                return self.pause()
            if self._status == "paused":
                return self.resume()
        return self.get_state()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            prev_thread = self._stop_current_thread_locked()
            self._status = "idle"
            self._chunks = []
            self._chunk_sections = []
            self._chunk_index = 0
            self._total_chunks = 0
            self._chunk_progress = 0.0
            self._current_text = ""
            self._current_section = ""
            self._seek_target = None

        if (
            prev_thread is not None
            and prev_thread.is_alive()
            and prev_thread is not threading.current_thread()
        ):
            prev_thread.join(timeout=1.5)
        self._persist_live_state()
        return self.get_state()

    def skip(self, delta: int) -> dict[str, Any]:
        with self._lock:
            if self._status in ("playing", "paused") and self._total_chunks > 0:
                target = max(0, min(self._total_chunks - 1, self._chunk_index + delta))
                self._seek_target = target
                self._chunk_index = target
                self._chunk_progress = 0.0
                self._current_text = self._chunks[target]
                self._current_section = (
                    self._chunk_sections[target] if target < len(self._chunk_sections) else ""
                )
                self._wake_event.set()
        self._persist_live_state()
        return self.get_state()

    def play_chime(self, kind: str = "done") -> None:
        cfg = load_config()
        vol = float(cfg.get("volume", self._volume))
        pcm = _build_chime_pcm(kind=kind, volume=vol, sample_rate=24000)
        if pcm.size == 0:
            return

        def _play() -> None:
            try:
                with sd.OutputStream(samplerate=24000, channels=1, dtype="float32") as stream:
                    stream.write(pcm.reshape(-1, 1))
            except Exception as exc:
                append_log(f"play_chime error: {exc!r}")

        threading.Thread(target=_play, daemon=True, name="gravyvoz-chime").start()

    def set_volume(self, volume: float) -> dict[str, Any]:
        clamped = max(0.0, min(1.5, float(volume)))
        with self._lock:
            self._volume = clamped
        self._persist_live_state()
        return self.get_state()

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            chunk_prog = round(self._chunk_progress, 3) if self._status in ("playing", "paused") else 0.0
            overall = (
                round((self._chunk_index + chunk_prog) / self._total_chunks, 3)
                if self._status in ("playing", "paused") and self._total_chunks > 0
                else 0.0
            )
            active_word = (
                estimate_active_word_index(self._current_text, chunk_prog)
                if self._status in ("playing", "paused")
                else -1
            )
            return {
                "status": self._status,
                "chunk_index": self._chunk_index,
                "total_chunks": self._total_chunks,
                "chunk_progress": chunk_prog,
                "overall_progress": max(0.0, min(1.0, overall)),
                "active_word_index": active_word,
                "current_text": self._current_text,
                "current_section": self._current_section,
                "engine": self._active_engine,
                "voice": self._active_voice,
                "lang": self._active_lang,
                "speed": self._active_speed,
                "volume": round(self._volume, 2),
                "meta": dict(self._meta),
                "last_error": self._last_error,
            }

    def play_latest(self, transcript_path: str = "", window_title: str = "") -> dict[str, Any]:
        cfg = load_config()
        state = load_state()
        preferred = resolve_active_transcript_path(
            transcript_path, state, window_title=window_title
        )
        resolved_path, messages = list_assistant_messages(preferred, limit=1)
        chosen_content = ""
        chosen_step = -1
        if messages:
            chosen_content = str(messages[0].get("content") or "")
            chosen_step = int(messages[0].get("step_index", -1))
        elif preferred:
            extracted = extract_last_assistant_reply(preferred)
            if extracted:
                chosen_step, chosen_content = extracted

        segments = clean_for_speech_segments(
            chosen_content,
            max_chars=int(cfg["max_chars"]),
            announce_code_blocks=bool(cfg["announce_code_blocks"]),
            brief=bool(cfg.get("brief_mode", False)),
            brief_threshold_chars=int(cfg.get("brief_threshold_chars", 600)),
        )
        cleaned = " ".join(s["text"] for s in segments).strip()
        if not cleaned:
            return self.replay_last()

        chosen_engine = str(cfg.get("engine") or "piper")
        chosen_voice = (
            str(cfg.get("edge_voice") or "es-MX-DaliaNeural")
            if chosen_engine == "edge"
            else str(cfg.get("voice") or "es_MX-claude-high")
        )
        return self.play_text(
            cleaned,
            engine=chosen_engine,
            voice=chosen_voice,
            speed=float(cfg["speed"]),
            meta={
                "source": "play_latest",
                "step_index": chosen_step,
                "transcript_path": resolved_path or preferred,
            },
            segments=segments,
        )

    def replay_last(self) -> dict[str, Any]:
        cfg = load_config()
        text = ""
        if SPEECH_FILE.is_file():
            try:
                text = SPEECH_FILE.read_text(encoding="utf-8").strip()
            except OSError:
                text = ""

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
            return self.get_state()

        chosen_engine = str(cfg.get("engine") or "piper")
        chosen_voice = (
            str(cfg.get("edge_voice") or "es-MX-DaliaNeural")
            if chosen_engine == "edge"
            else str(cfg.get("voice") or "es_MX-claude-high")
        )
        return self.play_text(
            text,
            engine=chosen_engine,
            voice=chosen_voice,
            speed=float(cfg["speed"]),
            meta={"source": "replay"},
        )

    def handle_ipc_command(self, cmd: dict[str, Any]) -> None:
        action = str(cmd.get("action") or "").strip().lower()
        if action in ("speak", "enqueue"):
            text = str(cmd.get("text") or "").strip()
            if text:
                meta = {
                    "source": "hook",
                    "conversation_id": cmd.get("conversation_id", ""),
                    "step_index": cmd.get("step_index", -1),
                    "transcript_path": cmd.get("transcript_path", ""),
                }
                fn = self.enqueue_or_play if action == "enqueue" else self.play_text
                fn(
                    text,
                    engine=cmd.get("engine") or None,
                    voice=cmd.get("voice") or None,
                    speed=cmd.get("speed"),
                    meta=meta,
                    segments=cmd.get("segments") if isinstance(cmd.get("segments"), list) else None,
                )
        elif action == "play_latest":
            self.play_latest(
                str(cmd.get("transcript_path") or ""),
                window_title=str(cmd.get("window_title") or ""),
            )
        elif action == "select_conversation":
            tp = str(cmd.get("transcript_path") or "").strip()
            cid = str(cmd.get("conversation_id") or "").strip()
            if tp or cid:
                st = load_state()
                if cid:
                    st["focused_conversation_id"] = cid
                if tp:
                    st["focused_transcript_path"] = tp
                save_state(st)
        elif action == "chime":
            self.play_chime(str(cmd.get("kind") or "done"))
        elif action == "set_volume":
            raw_vol = cmd.get("volume")
            if raw_vol is not None:
                try:
                    self.set_volume(float(raw_vol))
                except (TypeError, ValueError):
                    pass
        elif action == "stop":
            self.stop()
        elif action == "pause":
            self.pause()
        elif action == "resume":
            self.resume()
        elif action == "toggle_pause":
            self.toggle_pause()
        elif action == "next":
            self.skip(1)
        elif action == "prev":
            self.skip(-1)
        elif action == "replay":
            self.replay_last()

    def start_ipc_watcher(self) -> bool:
        if self._ipc_thread is not None and self._ipc_thread.is_alive():
            return True
        my_pid = os.getpid()
        if MCP_PID_FILE.is_file():
            try:
                existing_pid = int(MCP_PID_FILE.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                existing_pid = 0
            if existing_pid > 0 and existing_pid != my_pid and is_pid_running(existing_pid):
                return False

        self._ipc_stop.clear()
        try:
            MCP_PID_FILE.parent.mkdir(parents=True, exist_ok=True)
            MCP_PID_FILE.write_text(str(my_pid), encoding="utf-8")
        except OSError as exc:
            append_log(f"Failed to write MCP_PID_FILE: {exc!r}")

        self._persist_live_state()
        atexit.register(self.stop_ipc_watcher)

        def _watch() -> None:
            while not self._ipc_stop.is_set():
                try:
                    if INBOX_FILE.is_file():
                        raw = INBOX_FILE.read_text(encoding="utf-8")
                        try:
                            INBOX_FILE.unlink(missing_ok=True)
                        except OSError:
                            pass
                        cmd = json.loads(raw) if raw.strip() else None
                        if isinstance(cmd, dict):
                            cmd_id = cmd.get("id")
                            if cmd_id is None or cmd_id != self._last_inbox_id:
                                self._last_inbox_id = cmd_id
                                self.handle_ipc_command(cmd)
                except Exception as exc:
                    append_log(f"IPC watcher error: {exc!r}")
                self._ipc_stop.wait(0.08)

        self._ipc_thread = threading.Thread(
            target=_watch, daemon=True, name="gravyvoz-ipc-watcher"
        )
        self._ipc_thread.start()
        return True

    def stop_ipc_watcher(self) -> None:
        self._ipc_stop.set()
        self.stop()
        my_pid = str(os.getpid())
        try:
            if MCP_PID_FILE.is_file() and MCP_PID_FILE.read_text(encoding="utf-8").strip() == my_pid:
                MCP_PID_FILE.unlink(missing_ok=True)
        except OSError:
            pass
