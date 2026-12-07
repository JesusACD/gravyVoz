from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from audio_engine import AudioEngine, estimate_active_word_index
from edge_tts_synth import speed_to_edge_rate
from transcript import find_latest_transcript_path, list_assistant_messages


class _FakeStream:
    def __init__(self, *args, **kwargs) -> None:
        self.writes: list[np.ndarray] = []

    def start(self) -> None:
        pass

    def write(self, data: np.ndarray) -> None:
        self.writes.append(data)
        time.sleep(0.015)

    def stop(self) -> None:
        pass

    def close(self) -> None:
        pass


class TestAudioEngineAndTranscript(unittest.TestCase):
    def test_pause_resume_skip_and_stop_transitions(self) -> None:
        engine = AudioEngine()

        def fake_load_voice(voice_name: str):
            return voice_name or "fake-voice", object()

        def fake_synth(voice, text: str, speed: float):
            # 0.25s of silence at 22050 Hz -> multiple 40ms slices
            return 22050, np.zeros(int(22050 * 0.25), dtype=np.float32)

        with (
            mock.patch.object(engine, "_load_voice", side_effect=fake_load_voice),
            mock.patch.object(engine, "_synthesize_piper_chunk", side_effect=fake_synth),
            mock.patch("audio_engine.sd.OutputStream", side_effect=_FakeStream),
        ):
            st = engine.play_text(
                "Primera oración de prueba. Segunda oración de prueba. Tercera oración de prueba.",
                engine="piper",
                voice="es_MX-claude-high",
                speed=1.1,
            )
            self.assertEqual(st["status"], "playing")
            self.assertEqual(st["total_chunks"], 1)

            # Force multiple chunks by using longer text
            st = engine.play_text(
                ("Oración larga número uno para probar pausa y salto. " * 8).strip(),
                engine="piper",
                voice="es_MX-claude-high",
                speed=1.1,
            )
            self.assertGreaterEqual(st["total_chunks"], 2)

            time.sleep(0.03)
            paused = engine.pause()
            self.assertEqual(paused["status"], "paused")

            skipped = engine.skip(1)
            self.assertEqual(skipped["chunk_index"], 1)
            self.assertEqual(skipped["status"], "paused")

            resumed = engine.resume()
            self.assertEqual(resumed["status"], "playing")

            stopped = engine.stop()
            self.assertEqual(stopped["status"], "idle")
            self.assertEqual(stopped["total_chunks"], 0)

    def test_list_assistant_messages_and_latest_transcript(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp)
            logs_old = brain / "conv-old" / ".system_generated" / "logs"
            logs_new = brain / "conv-new" / ".system_generated" / "logs"
            logs_old.mkdir(parents=True)
            logs_new.mkdir(parents=True)

            old_file = logs_old / "transcript_full.jsonl"
            old_file.write_text(
                json.dumps(
                    {
                        "step_index": 1,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "content": "Vieja conversación",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            time.sleep(0.02)

            new_file = logs_new / "transcript_full.jsonl"
            records = [
                {"step_index": 0, "type": "USER_INPUT", "content": "Hola"},
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-12-06T12:00:00Z",
                    "content": "Primera respuesta.",
                },
                {
                    "step_index": 3,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-12-06T12:01:00Z",
                    "content": "Segunda respuesta más reciente.",
                },
            ]
            new_file.write_text(
                "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8"
            )

            latest = find_latest_transcript_path(brain_dir=brain)
            self.assertEqual(latest, new_file)

            resolved, msgs = list_assistant_messages(brain_dir=brain, limit=10)
            self.assertEqual(Path(resolved), new_file)
            self.assertEqual(len(msgs), 2)
            self.assertEqual(msgs[0]["step_index"], 3)
            self.assertEqual(msgs[0]["content"], "Segunda respuesta más reciente.")
            self.assertEqual(msgs[1]["step_index"], 1)

    def test_handle_ipc_command_routes_speak_pause_stop(self) -> None:
        engine = AudioEngine()
        with mock.patch.object(engine, "play_text") as play_mock:
            engine.handle_ipc_command({"action": "speak", "text": "Hola", "speed": 1.2})
            play_mock.assert_called_once()
        with mock.patch.object(engine, "pause") as pause_mock:
            engine.handle_ipc_command({"action": "pause"})
            pause_mock.assert_called_once()
        with mock.patch.object(engine, "stop") as stop_mock:
            engine.handle_ipc_command({"action": "stop"})
            stop_mock.assert_called_once()

    def test_speed_to_edge_rate_conversions_and_clamping(self) -> None:
        self.assertEqual(speed_to_edge_rate(0.7), "-30%")
        self.assertEqual(speed_to_edge_rate(1.0), "+0%")
        self.assertEqual(speed_to_edge_rate(1.1), "+10%")
        self.assertEqual(speed_to_edge_rate(1.5), "+50%")
        self.assertEqual(speed_to_edge_rate(0.2), "-50%")
        self.assertEqual(speed_to_edge_rate(3.0), "+100%")

    def test_edge_engine_pause_resume_stop_and_piper_fallback(self) -> None:
        engine = AudioEngine()

        def fake_edge_pcm(text: str, voice: str = "es-MX-DaliaNeural", speed: float = 1.0):
            return 24000, np.zeros(int(24000 * 0.25), dtype=np.float32)

        with (
            mock.patch("audio_engine.synthesize_edge_pcm", side_effect=fake_edge_pcm),
            mock.patch("audio_engine.sd.OutputStream", side_effect=_FakeStream),
        ):
            st = engine.play_text(
                "Oración uno con Edge TTS.",
                engine="edge",
                voice="es-MX-DaliaNeural",
                speed=1.1,
            )
            self.assertEqual(st["status"], "playing")
            self.assertEqual(st["engine"], "edge")
            self.assertEqual(st["voice"], "es-MX-DaliaNeural")

            time.sleep(0.03)
            self.assertEqual(engine.pause()["status"], "paused")
            self.assertEqual(engine.resume()["status"], "playing")
            self.assertEqual(engine.stop()["status"], "idle")

        # Test automatic fallback to Piper when Edge fails
        fallback_called = threading.Event()

        def fake_load_voice(voice_name: str):
            return voice_name or "es_MX-claude-high", object()

        def fake_piper_chunk(voice, text: str, speed: float):
            fallback_called.set()
            return 22050, np.zeros(int(22050 * 0.08), dtype=np.float32)

        with (
            mock.patch("audio_engine.synthesize_edge_pcm", side_effect=RuntimeError("offline")),
            mock.patch.object(engine, "_load_voice", side_effect=fake_load_voice),
            mock.patch.object(engine, "_synthesize_piper_chunk", side_effect=fake_piper_chunk),
            mock.patch("audio_engine.sd.OutputStream", side_effect=_FakeStream),
        ):
            engine.play_text(
                "Respaldo automático a Piper.",
                engine="edge",
                voice="es-MX-DaliaNeural",
                speed=1.0,
            )
            self.assertTrue(fallback_called.wait(timeout=1.5))
            time.sleep(0.05)
            st = engine.get_state()
            self.assertIn("Piper", st["last_error"])
            engine.stop()

    def test_enqueue_or_play_appends_chunks_and_persists_live_state(self) -> None:
        engine = AudioEngine()
        with tempfile.TemporaryDirectory() as tmp:
            live_file = Path(tmp) / "live_state.json"

            def fake_load_voice(voice_name: str):
                return voice_name or "es_MX-claude-high", object()

            def fake_synth(voice, text: str, speed: float):
                return 22050, np.zeros(int(22050 * 0.25), dtype=np.float32)

            with (
                mock.patch("audio_engine.LIVE_STATE_FILE", live_file),
                mock.patch.object(engine, "_load_voice", side_effect=fake_load_voice),
                mock.patch.object(engine, "_synthesize_piper_chunk", side_effect=fake_synth),
                mock.patch("audio_engine.sd.OutputStream", side_effect=_FakeStream),
            ):
                st1 = engine.enqueue_or_play(
                    "Primer avance de progreso.",
                    engine="piper",
                    voice="es_MX-claude-high",
                    meta={"conversation_id": "conv-1", "step_index": 5},
                )
                self.assertEqual(st1["status"], "playing")
                self.assertEqual(st1["total_chunks"], 1)

                st2 = engine.enqueue_or_play(
                    "Segundo avance en el mismo turno.",
                    engine="piper",
                    voice="es_MX-claude-high",
                    meta={"conversation_id": "conv-1", "step_index": 7},
                )
                self.assertEqual(st2["total_chunks"], 2)
                self.assertTrue(live_file.is_file())
                persisted = json.loads(live_file.read_text(encoding="utf-8"))
                self.assertIn(persisted["status"], ("playing", "idle"))
                engine.stop()

    def test_hook_post_invocation_dedup_and_pre_invocation_isolation(self) -> None:
        import hook

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            transcript_path = tmp_dir / "transcript_full.jsonl"
            transcript_path.write_text(
                "\n".join(
                    [
                        json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "Haz algo"}),
                        json.dumps(
                            {
                                "step_index": 2,
                                "source": "MODEL",
                                "type": "PLANNER_RESPONSE",
                                "content": "Avanzando con las pruebas.",
                                "tool_calls": [{"name": "run_command"}],
                            }
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            saved_state: dict = {}

            def fake_load_state():
                return dict(saved_state)

            def fake_save_state(st: dict):
                saved_state.clear()
                saved_state.update(st)

            cfg = {
                "enabled": True,
                "engine": "piper",
                "voice": "es_MX-claude-high",
                "edge_voice": "es-MX-DaliaNeural",
                "speed": 1.1,
                "max_chars": 3500,
                "interrupt_on_new_prompt": True,
                "announce_code_blocks": True,
                "read_progress_updates": True,
            }

            with (
                mock.patch.object(hook, "load_config", return_value=cfg),
                mock.patch.object(hook, "load_state", side_effect=fake_load_state),
                mock.patch.object(hook, "save_state", side_effect=fake_save_state),
                mock.patch.object(hook, "send_mcp_command", return_value=True) as send_mock,
                mock.patch.object(hook, "stop_playback") as stop_mock,
                mock.patch.object(hook, "PID_FILE", tmp_dir / "missing.pid"),
                mock.patch.object(hook, "MCP_PID_FILE", transcript_path),
            ):
                # 1. PostInvocation speaks intermediate step 2 via enqueue
                hook._handle_post_invocation(
                    {
                        "hookEventName": "PostInvocation",
                        "conversationId": "conv-A",
                        "lastUserInput": "Haz algo",
                        "transcriptPath": str(transcript_path),
                    }
                )
                self.assertEqual(send_mock.call_count, 1)
                self.assertEqual(send_mock.call_args[0][0]["action"], "enqueue")
                self.assertEqual(saved_state["last_spoken_step"], 2)

                # 2. Stop with same step 2 is deduplicated (not spoken again)
                hook._handle_stop(
                    {
                        "hookEventName": "Stop",
                        "terminationReason": "NO_TOOL_CALL",
                        "conversationId": "conv-A",
                        "lastUserInput": "Haz algo",
                        "transcriptPath": str(transcript_path),
                    }
                )
                self.assertEqual(send_mock.call_count, 1)

                # 3. PreInvocation from a DIFFERENT conversation does NOT interrupt conv-A
                hook._handle_pre_invocation(
                    {
                        "hookEventName": "PreInvocation",
                        "conversationId": "conv-B",
                        "lastUserInput": "Otro chat",
                        "initialNumSteps": 10,
                    }
                )
                stop_mock.assert_not_called()

                # 4. PreInvocation from the SAME conversation with new prompt DOES interrupt
                hook._handle_pre_invocation(
                    {
                        "hookEventName": "PreInvocation",
                        "conversationId": "conv-A",
                        "lastUserInput": "Nuevo prompt",
                        "initialNumSteps": 5,
                    }
                )
                stop_mock.assert_called_once()

    def test_floating_widget_antigravity_window_visibility_rules(self) -> None:
        from floating_widget import is_antigravity_window, should_show_widget

        self.assertTrue(is_antigravity_window("Antigravity.exe", "gravyVoz"))
        self.assertTrue(is_antigravity_window("antigravity.exe", ""))
        self.assertTrue(is_antigravity_window("electron.exe", "Antigravity - Workspace"))
        self.assertFalse(is_antigravity_window("chrome.exe", "Antigravity docs"))
        self.assertFalse(is_antigravity_window("Code.exe", "Antigravity"))

        # Show when Antigravity is foreground
        self.assertTrue(
            should_show_widget(
                only_in_antigravity=True,
                fg_is_antigravity=True,
                fg_is_self=False,
                ag_still_visible=True,
                is_dragging=False,
            )
        )
        # Hide when switching to Chrome/other app
        self.assertFalse(
            should_show_widget(
                only_in_antigravity=True,
                fg_is_antigravity=False,
                fg_is_self=False,
                ag_still_visible=True,
                is_dragging=False,
            )
        )
        # Keep visible while clicking widget button if Antigravity isn't minimized
        self.assertTrue(
            should_show_widget(
                only_in_antigravity=True,
                fg_is_antigravity=False,
                fg_is_self=True,
                ag_still_visible=True,
                is_dragging=False,
            )
        )
        # Hide if widget is focused but Antigravity was minimized
        self.assertFalse(
            should_show_widget(
                only_in_antigravity=True,
                fg_is_antigravity=False,
                fg_is_self=True,
                ag_still_visible=False,
                is_dragging=False,
            )
        )
        # Always show when dragging or when restriction is disabled
        self.assertTrue(
            should_show_widget(
                only_in_antigravity=True,
                fg_is_antigravity=False,
                fg_is_self=False,
                ag_still_visible=False,
                is_dragging=True,
            )
        )
        self.assertTrue(
            should_show_widget(
                only_in_antigravity=False,
                fg_is_antigravity=False,
                fg_is_self=False,
                ag_still_visible=False,
                is_dragging=False,
            )
        )

    def test_floating_widget_clamps_and_docks_strictly_inside_antigravity_on_any_monitor(self) -> None:
        from floating_widget import clamp_inside_rect, compute_docked_position

        w, h = 280, 44
        # Antigravity on Monitor 2 (right side)
        mon2_rect = (1920, 0, 3840, 1080)
        x, y = compute_docked_position(mon2_rect, w, h, offset_right=24, offset_bottom=76)
        self.assertEqual((x, y), (3840 - w - 24, 1080 - h - 76))
        self.assertGreaterEqual(x, 1930)
        self.assertLessEqual(x + w, 3830)

        # Antigravity on left secondary monitor (negative coordinates)
        neg_rect = (-1920, 0, 0, 1080)
        nx, ny = compute_docked_position(neg_rect, w, h, offset_right=24, offset_bottom=76)
        self.assertEqual((nx, ny), (0 - w - 24, 1080 - h - 76))
        self.assertGreaterEqual(nx, -1910)
        self.assertLessEqual(nx + w, -10)

        # Dragging outside Antigravity's borders clamps strictly back inside
        cx, cy = clamp_inside_rect(100, -50, w, h, mon2_rect)
        self.assertEqual((cx, cy), (1930, 36))
        cx2, cy2 = clamp_inside_rect(5000, 2000, w, h, mon2_rect)
        self.assertEqual((cx2, cy2), (3840 - w - 10, 1080 - h - 10))

    def test_word_progress_estimator_and_karaoke_window(self) -> None:
        from floating_widget import build_karaoke_window

        self.assertEqual(estimate_active_word_index("", 0.5), -1)
        self.assertEqual(estimate_active_word_index("Hola mundo de prueba.", 0.0), 0)
        self.assertEqual(estimate_active_word_index("Hola mundo de prueba.", 1.0), 3)
        mid = estimate_active_word_index("Primera oración larga, segunda parte final.", 0.5)
        self.assertTrue(1 <= mid <= 4)

        # Short text fits without ellipses
        words, rel, pre, suf = build_karaoke_window("Uno dos tres cuatro", 2, max_words=12)
        self.assertEqual(words, ["Uno", "dos", "tres", "cuatro"])
        self.assertEqual(rel, 2)
        self.assertFalse(pre)
        self.assertFalse(suf)

        # Long text produces sliding window with prefix/suffix ellipses
        long_text = " ".join(f"pal{i}" for i in range(25))
        w2, rel2, pre2, suf2 = build_karaoke_window(long_text, 12, max_words=10)
        self.assertEqual(len(w2), 10)
        self.assertTrue(pre2)
        self.assertTrue(suf2)
        self.assertEqual(w2[rel2], "pal12")

    def test_audio_engine_get_state_includes_word_and_overall_progress(self) -> None:
        engine = AudioEngine()

        def fake_load_voice(voice_name: str):
            return voice_name or "es_MX-claude-high", object()

        def fake_synth(voice, text: str, speed: float):
            return 22050, np.zeros(int(22050 * 0.3), dtype=np.float32)

        with (
            mock.patch.object(engine, "_load_voice", side_effect=fake_load_voice),
            mock.patch.object(engine, "_synthesize_piper_chunk", side_effect=fake_synth),
            mock.patch("audio_engine.sd.OutputStream", side_effect=_FakeStream),
        ):
            engine.play_text(
                "Primera palabra segunda tercera cuarta quinta sexta.",
                engine="piper",
                voice="es_MX-claude-high",
                speed=1.0,
            )
            time.sleep(0.08)
            st = engine.pause()
            self.assertIn("chunk_progress", st)
            self.assertIn("overall_progress", st)
            self.assertIn("active_word_index", st)
            self.assertGreaterEqual(st["active_word_index"], 0)
            self.assertGreaterEqual(st["overall_progress"], 0.0)
            self.assertLessEqual(st["overall_progress"], 1.0)
            stopped = engine.stop()
            self.assertEqual(stopped["active_word_index"], -1)
            self.assertEqual(stopped["overall_progress"], 0.0)

    def test_audio_engine_tracks_current_section_across_segments(self) -> None:
        engine = AudioEngine()

        def fake_load_voice(voice_name: str):
            return voice_name or "es_MX-claude-high", object()

        def fake_synth(voice, text: str, speed: float):
            return 22050, np.zeros(int(22050 * 0.25), dtype=np.float32)

        segments = [
            {"section": "Resumen", "text": "Primer bloque de prueba."},
            {"section": "Verificación", "text": "Segundo bloque de prueba."},
        ]
        with (
            mock.patch.object(engine, "_load_voice", side_effect=fake_load_voice),
            mock.patch.object(engine, "_synthesize_piper_chunk", side_effect=fake_synth),
            mock.patch("audio_engine.sd.OutputStream", side_effect=_FakeStream),
        ):
            st = engine.play_text(
                "Primer bloque de prueba. Segundo bloque de prueba.",
                engine="piper",
                voice="es_MX-claude-high",
                segments=segments,
            )
            self.assertEqual(st["current_section"], "Resumen")
            self.assertEqual(st["total_chunks"], 2)

            skipped = engine.skip(1)
            self.assertEqual(skipped["current_section"], "Verificación")
            stopped = engine.stop()
            self.assertEqual(stopped["current_section"], "")

    def test_audio_engine_live_volume_and_clamping(self) -> None:
        engine = AudioEngine()
        st_low = engine.set_volume(-0.5)
        self.assertEqual(st_low["volume"], 0.0)
        st_high = engine.set_volume(2.5)
        self.assertEqual(st_high["volume"], 1.5)

        written: list[np.ndarray] = []

        class _CaptureStream(_FakeStream):
            def write(self, data: np.ndarray) -> None:
                written.append(data.copy())

        def fake_load_voice(voice_name: str):
            return voice_name or "es_MX-claude-high", object()

        def fake_synth(voice, text: str, speed: float):
            return 22050, np.full(1024, 0.5, dtype=np.float32)

        with (
            mock.patch.object(engine, "_load_voice", side_effect=fake_load_voice),
            mock.patch.object(engine, "_synthesize_piper_chunk", side_effect=fake_synth),
            mock.patch("audio_engine.sd.OutputStream", side_effect=_CaptureStream),
            mock.patch("audio_engine.load_config", return_value={"engine": "piper", "voice": "es_MX-claude-high", "speed": 1.0, "volume": 0.4}),
        ):
            engine.play_text("Prueba de volumen.", engine="piper", voice="es_MX-claude-high")
            time.sleep(0.1)
            engine.stop()

        self.assertTrue(len(written) > 0)
        self.assertAlmostEqual(float(written[0][0, 0]), 0.2, places=3)

        engine.handle_ipc_command({"action": "set_volume", "volume": 0.75})
        self.assertEqual(engine.get_state()["volume"], 0.75)

    def test_language_detection_spanish_and_english(self) -> None:
        from lang_detect import detect_language

        self.assertEqual(detect_language("Hola, ya actualicé los archivos y corrí las pruebas."), "es")
        self.assertEqual(detect_language("El archivo config.json tiene la ruta del API."), "es")
        self.assertEqual(
            detect_language("The build completed successfully and all unit tests passed without errors."),
            "en",
        )
        self.assertEqual(
            detect_language("We shouldn't change this configuration before testing it locally."),
            "en",
        )
        self.assertEqual(detect_language("OK"), "es")

    def test_pronunciation_dictionary_defaults_and_custom_overrides(self) -> None:
        from pronunciation import apply_pronunciation

        out_es = apply_pronunciation(
            "Revisa el PR del API de Antigravity en GitHub y el archivo README.json con pytest.",
            lang="es",
            custom_map={},
        )
        self.assertIn("pull request", out_es)
        self.assertIn("A P I", out_es)
        self.assertIn("Antigráviti", out_es)
        self.assertIn("Git Jab", out_es)
        self.assertIn("ridmi", out_es)
        self.assertIn("yeison", out_es)
        self.assertIn("pai test", out_es)

        # Case-sensitive acronym should not corrupt normal lowercase words
        out_lower = apply_pronunciation("ui no cambia pero UI sí.", lang="es", custom_map={})
        self.assertIn("ui no cambia", out_lower)
        self.assertIn("interfaz sí", out_lower)

        # English text is passed through unchanged
        en_in = "Check the API PR on GitHub with pytest."
        self.assertEqual(apply_pronunciation(en_in, lang="en", custom_map={}), en_in)

        # Custom override & disable via empty string
        out_custom = apply_pronunciation(
            "Usa FastAPI con JSON.",
            lang="es",
            custom_map={"FastAPI": "Fast A P I", "JSON": ""},
        )
        self.assertIn("Fast A P I", out_custom)
        self.assertIn("JSON", out_custom)

    def test_pronunciation_normalizes_filenames_hashes_diffs_and_identifiers(self) -> None:
        from cleaner import clean_for_speech
        from pronunciation import apply_pronunciation

        raw = (
            "Listo! Ya quedó subido a GitHub en https://github.com/JesusACD/gravyVoz:\n"
            "Commit: 849ab03 en main (2 files changed, +66 -8)\n"
            "Incluye: botón ◂ / ▸ en floating_widget.py y persistencia de widget_collapsed "
            "en config.py con load_config() y AudioEngine."
        )
        cleaned = clean_for_speech(raw)
        spoken = apply_pronunciation(cleaned, lang="es", custom_map={})
        self.assertIn("Git Jab", spoken)
        self.assertIn("barra", spoken)
        self.assertIn("8 4 9 a b 0 3", spoken)
        self.assertIn("2 archivos modificados", spoken)
        self.assertIn("66 líneas agregadas y 8 eliminadas", spoken)
        self.assertIn("floating widget punto pai", spoken)
        self.assertIn("widget collapsed", spoken)
        self.assertIn("config punto pai", spoken)
        self.assertIn("load config", spoken)
        self.assertIn("Audio Engine", spoken)
        self.assertNotIn("◂", spoken)
        self.assertNotIn("()", spoken)

    def test_audio_engine_auto_switches_voice_for_english_and_builds_chime(self) -> None:
        from audio_engine import _build_chime_pcm

        pcm_done = _build_chime_pcm("done", volume=0.8)
        pcm_bg = _build_chime_pcm("bg_done", volume=0.8)
        self.assertEqual(pcm_done.dtype, np.float32)
        self.assertGreater(pcm_done.size, 1000)
        self.assertGreater(pcm_bg.size, 1000)
        self.assertEqual(_build_chime_pcm("done", volume=0.0).size, 0)

        engine = AudioEngine()
        calls: list[tuple[str, str]] = []

        def fake_edge_pcm(text: str, voice: str = "es-MX-DaliaNeural", speed: float = 1.0):
            calls.append((voice, text))
            return 24000, np.zeros(int(24000 * 0.1), dtype=np.float32)

        cfg_stub = {
            "engine": "edge",
            "voice": "es_MX-claude-high",
            "edge_voice": "es-MX-DaliaNeural",
            "edge_voice_en": "en-US-AndrewNeural",
            "auto_detect_language": True,
            "pronunciation_enabled": True,
            "volume": 0.5,
        }
        with (
            mock.patch("audio_engine.load_config", return_value=cfg_stub),
            mock.patch("pronunciation.load_custom_pronunciations", return_value={}),
            mock.patch("audio_engine.synthesize_edge_pcm", side_effect=fake_edge_pcm),
            mock.patch("audio_engine.sd.OutputStream", side_effect=_FakeStream),
        ):
            engine.play_text(
                "The tests passed without any errors.",
                engine="edge",
                voice="es-MX-DaliaNeural",
                speed=1.0,
            )
            time.sleep(0.15)
            engine.stop()

        self.assertTrue(len(calls) >= 1)
        self.assertEqual(calls[0][0], "en-US-AndrewNeural")

    def test_hook_active_chat_filter_and_completion_chimes(self) -> None:
        import hook

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            transcript_path = tmp_dir / "transcript_full.jsonl"
            transcript_path.write_text(
                json.dumps(
                    {
                        "step_index": 4,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "content": "Terminé la tarea en segundo plano.",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            saved_state: dict = {"focused_conversation_id": "conv-active"}

            def fake_load_state():
                return dict(saved_state)

            def fake_save_state(st: dict):
                saved_state.clear()
                saved_state.update(st)

            cfg_active = {
                "enabled": True,
                "engine": "piper",
                "voice": "es_MX-claude-high",
                "edge_voice": "es-MX-DaliaNeural",
                "speed": 1.1,
                "max_chars": 3500,
                "interrupt_on_new_prompt": True,
                "announce_code_blocks": True,
                "read_progress_updates": True,
                "brief_mode": False,
                "brief_threshold_chars": 600,
                "only_active_chat": True,
                "completion_chime": True,
            }

            with (
                mock.patch.object(hook, "load_config", return_value=cfg_active),
                mock.patch.object(hook, "load_state", side_effect=fake_load_state),
                mock.patch.object(hook, "save_state", side_effect=fake_save_state),
                mock.patch.object(hook, "send_mcp_command", return_value=True) as send_mock,
                mock.patch.object(hook, "MCP_PID_FILE", transcript_path),
            ):
                # Background chat finishes -> skipped for TTS, plays bg_done chime
                hook._handle_stop(
                    {
                        "hookEventName": "Stop",
                        "terminationReason": "NO_TOOL_CALL",
                        "conversationId": "conv-background",
                        "transcriptPath": str(transcript_path),
                    }
                )
                send_mock.assert_called_once_with({"action": "chime", "kind": "bg_done"})

            # Auto-read disabled -> plays subtle 'done' chime on Stop
            cfg_muted = dict(cfg_active, enabled=False)
            with (
                mock.patch.object(hook, "load_config", return_value=cfg_muted),
                mock.patch.object(hook, "load_state", side_effect=fake_load_state),
                mock.patch.object(hook, "save_state", side_effect=fake_save_state),
                mock.patch.object(hook, "send_mcp_command", return_value=True) as send_mock2,
            ):
                hook._handle_stop(
                    {
                        "hookEventName": "Stop",
                        "terminationReason": "NO_TOOL_CALL",
                        "conversationId": "conv-active",
                        "transcriptPath": str(transcript_path),
                    }
                )
                send_mock2.assert_called_once_with({"action": "chime", "kind": "done"})

    def test_floating_widget_hotkey_guard(self) -> None:
        from floating_widget import is_hotkey_allowed

        self.assertFalse(
            is_hotkey_allowed(
                hotkeys_enabled=False,
                only_in_antigravity=False,
                fg_is_antigravity=True,
                fg_is_self=False,
            )
        )
        self.assertTrue(
            is_hotkey_allowed(
                hotkeys_enabled=True,
                only_in_antigravity=True,
                fg_is_antigravity=True,
                fg_is_self=False,
            )
        )
        self.assertFalse(
            is_hotkey_allowed(
                hotkeys_enabled=True,
                only_in_antigravity=True,
                fg_is_antigravity=False,
                fg_is_self=False,
            )
        )
        self.assertTrue(
            is_hotkey_allowed(
                hotkeys_enabled=True,
                only_in_antigravity=False,
                fg_is_antigravity=False,
                fg_is_self=False,
            )
        )

    def test_multi_window_focus_transcript_and_per_conversation_dedup(self) -> None:
        import hook
        from transcript import resolve_active_transcript_path

        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp)
            conv_a_logs = brain / "conv-A" / ".system_generated" / "logs"
            conv_b_logs = brain / "conv-B" / ".system_generated" / "logs"
            conv_a_logs.mkdir(parents=True)
            conv_b_logs.mkdir(parents=True)

            tp_a = conv_a_logs / "transcript_full.jsonl"
            tp_b = conv_b_logs / "transcript_full.jsonl"
            tp_a.write_text(
                json.dumps(
                    {
                        "step_index": 10,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "content": "Respuesta ventana A.",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            tp_b.write_text(
                json.dumps(
                    {
                        "step_index": 5,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "content": "Respuesta ventana B.",
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            # Active/focused window B must win over stale last_transcript_path from window A
            resolved = resolve_active_transcript_path(
                "",
                {
                    "last_transcript_path": str(tp_a),
                    "focused_conversation_id": "conv-B",
                    "focused_transcript_path": str(tp_b),
                },
                brain_dir=brain,
            )
            self.assertEqual(Path(resolved), tp_b)

            # Matching window_title takes priority over focused_transcript_path when switching tabs
            with mock.patch(
                "transcript.find_conversation_id_for_window_title",
                return_value="conv-A",
            ):
                resolved_by_title = resolve_active_transcript_path(
                    "",
                    {
                        "last_transcript_path": str(tp_b),
                        "focused_conversation_id": "conv-B",
                        "focused_transcript_path": str(tp_b),
                    },
                    window_title="Ventana A - Antigravity",
                    brain_dir=brain,
                )
            self.assertEqual(Path(resolved_by_title), tp_a)

            # Per-conversation spoken_steps avoids re-reading conv-A after conv-B speaks
            saved_state: dict = {}

            def fake_load_state():
                return dict(saved_state)

            def fake_save_state(st: dict):
                saved_state.clear()
                saved_state.update(st)

            cfg = {
                "enabled": True,
                "engine": "piper",
                "voice": "es_MX-claude-high",
                "edge_voice": "es-MX-DaliaNeural",
                "speed": 1.1,
                "max_chars": 3500,
                "interrupt_on_new_prompt": True,
                "announce_code_blocks": True,
                "read_progress_updates": True,
                "only_active_chat": False,
            }

            with (
                mock.patch.object(hook, "load_config", return_value=cfg),
                mock.patch.object(hook, "load_state", side_effect=fake_load_state),
                mock.patch.object(hook, "save_state", side_effect=fake_save_state),
                mock.patch.object(hook, "send_mcp_command", return_value=True) as send_mock,
                mock.patch.object(hook, "MCP_PID_FILE", brain / "missing.pid"),
            ):
                hook._handle_pre_invocation(
                    {
                        "hookEventName": "PreInvocation",
                        "conversationId": "conv-B",
                        "lastUserInput": "",
                        "transcriptPath": str(tp_b),
                    }
                )
                self.assertEqual(saved_state["focused_conversation_id"], "conv-B")
                self.assertEqual(saved_state["focused_transcript_path"], str(tp_b))

                hook._handle_post_invocation(
                    {
                        "hookEventName": "PostInvocation",
                        "conversationId": "conv-A",
                        "transcriptPath": str(tp_a),
                    }
                )
                hook._handle_post_invocation(
                    {
                        "hookEventName": "PostInvocation",
                        "conversationId": "conv-B",
                        "transcriptPath": str(tp_b),
                    }
                )
                self.assertEqual(send_mock.call_count, 2)

                # Stop for conv-A at same step 10 must still be deduplicated
                hook._handle_stop(
                    {
                        "hookEventName": "Stop",
                        "terminationReason": "NO_TOOL_CALL",
                        "conversationId": "conv-A",
                        "transcriptPath": str(tp_a),
                    }
                )
                self.assertEqual(send_mock.call_count, 2)


if __name__ == "__main__":
    unittest.main()
