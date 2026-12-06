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


if __name__ == "__main__":
    unittest.main()
