from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from transcript import extract_last_assistant_reply


class TestTranscript(unittest.TestCase):
    def test_prefers_transcript_full_over_truncated_transcript(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            compact = tmp_dir / "transcript.jsonl"
            full = tmp_dir / "transcript_full.jsonl"

            compact_records = [
                {"step_index": 0, "type": "USER_INPUT", "content": "Hola"},
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "content": "Hola\n<truncated 500 bytes>",
                    "truncated_fields": ["content"],
                },
            ]
            full_records = [
                {"step_index": 0, "type": "USER_INPUT", "content": "Hola"},
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "content": "Respuesta completa sin truncar.",
                },
            ]
            compact.write_text(
                "\n".join(json.dumps(r) for r in compact_records), encoding="utf-8"
            )
            full.write_text(
                "\n".join(json.dumps(r) for r in full_records), encoding="utf-8"
            )

            result = extract_last_assistant_reply(str(compact))
            self.assertEqual(result, (1, "Respuesta completa sin truncar."))

    def test_stops_at_latest_user_input(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            records = [
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "content": "Respuesta vieja",
                },
                {"step_index": 2, "type": "USER_INPUT", "content": "Nueva pregunta"},
                {"step_index": 3, "source": "MODEL", "type": "GENERIC", "content": "tool"},
            ]
            p.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
            self.assertIsNone(extract_last_assistant_reply(str(p)))

    def test_falls_back_to_primary_when_full_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            records = [
                {"step_index": 0, "type": "USER_INPUT", "content": "Hola"},
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "content": "Solo compacto disponible.",
                },
            ]
            p.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
            self.assertEqual(
                extract_last_assistant_reply(str(p)), (1, "Solo compacto disponible.")
            )

    def test_list_recent_conversations_strips_user_request_tags(self) -> None:
        import os
        from transcript import list_recent_conversations

        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp)
            c1 = brain / "conv-1" / ".system_generated" / "logs"
            c2 = brain / "conv-2" / ".system_generated" / "logs"
            c1.mkdir(parents=True)
            c2.mkdir(parents=True)

            f1 = c1 / "transcript_full.jsonl"
            f1.write_text(
                json.dumps(
                    {
                        "type": "USER_INPUT",
                        "content": "<USER_REQUEST>\nPrimer chat de prueba\n</USER_REQUEST>\n<ADDITIONAL_METADATA>x</ADDITIONAL_METADATA>",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            f2 = c2 / "transcript_full.jsonl"
            f2.write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "type": "USER_INPUT",
                                "content": "<USER_REQUEST>\n/plan Segundo chat reciente\n</USER_REQUEST>",
                            }
                        ),
                        json.dumps(
                            {
                                "source": "MODEL",
                                "type": "PLANNER_RESPONSE",
                                "content": "### Listo\nLa última respuesta del segundo chat en d:\\Dev\\gravyVoz\\scripts\\hook.py.",
                            }
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            os.utime(f1, (1000, 1000))
            os.utime(f2, (2000, 2000))

            convs = list_recent_conversations(limit=10, brain_dir=brain)
            self.assertEqual(len(convs), 2)
            self.assertEqual(convs[0]["conversation_id"], "conv-2")
            self.assertEqual(convs[0]["project"], "gravyVoz")
            self.assertIn("última respuesta del segundo chat", convs[0]["title"])
            self.assertEqual(convs[1]["title"], "Primer chat de prueba")


if __name__ == "__main__":
    unittest.main()
