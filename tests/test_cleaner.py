from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from cleaner import clean_for_speech, clean_for_speech_segments


class TestCleaner(unittest.TestCase):
    def test_replaces_fenced_code_block_with_language(self) -> None:
        raw = "Aquí tienes el cambio:\n```python\nprint('hola')\n```\nListo."
        out = clean_for_speech(raw)
        self.assertIn("Hay un bloque de código en Python.", out)
        self.assertNotIn("print('hola')", out)
        self.assertIn("Listo.", out)

    def test_hides_code_announcement_when_disabled(self) -> None:
        raw = "Inicio.\n```js\nconsole.log(1)\n```\nFin."
        out = clean_for_speech(raw, announce_code_blocks=False)
        self.assertNotIn("bloque de código", out)
        self.assertEqual(out, "Inicio. Fin.")

    def test_converts_short_markdown_table(self) -> None:
        raw = (
            "| Motor | Estado |\n"
            "| :--- | :--- |\n"
            "| Piper | Listo |\n"
            "| Windows | Offline |\n"
        )
        out = clean_for_speech(raw)
        self.assertIn("Motor: Piper, Estado: Listo.", out)
        self.assertIn("Motor: Windows, Estado: Offline.", out)
        self.assertNotIn("|", out)

    def test_summarizes_large_markdown_table(self) -> None:
        rows = "\n".join(f"| item{i} | ok |" for i in range(8))
        raw = f"| Nombre | Estado |\n| --- | --- |\n{rows}\n"
        out = clean_for_speech(raw)
        self.assertEqual(out, "Hay una tabla con datos en el chat.")

    def test_strips_links_urls_paths_html_and_emojis(self) -> None:
        raw = (
            "Revisa [este archivo](file:///C:/workspace/gravyVoz/scripts/hook.py) "
            "en `C:\\Users\\dev\\app.py` y visita https://example.com/docs "
            "con <kbd>Ctrl</kbd>+<kbd>C</kbd> 🚀.\n"
            "<plugin-card catalog-id=\"foo\"></plugin-card>"
        )
        out = clean_for_speech(raw)
        self.assertIn("Revisa este archivo", out)
        self.assertIn("app.py", out)
        self.assertNotIn("C:\\Users", out)
        self.assertNotIn("https://", out)
        self.assertNotIn("<kbd>", out)
        self.assertNotIn("plugin-card", out)
        self.assertNotIn("🚀", out)

    def test_adds_pause_punctuation_to_headings_and_bullets(self) -> None:
        raw = "## Resumen\n- Primer punto\n- Segundo punto ya termina.\n"
        out = clean_for_speech(raw)
        self.assertEqual(out, "Resumen. Primer punto. Segundo punto ya termina.")

    def test_truncates_long_text_cleanly(self) -> None:
        raw = "Oración uno muy clara. " * 20
        out = clean_for_speech(raw, max_chars=140)
        self.assertLessEqual(len(out), 140)
        self.assertTrue(out.endswith("El resto continúa en el chat."))

    def test_clean_for_speech_segments_tracks_headings_and_ignores_code_hashes(self) -> None:
        raw = (
            "### Qué se corrigió\n"
            "Soporte multi-monitor listo.\n"
            "```python\n"
            "# comentario que no es titulo\n"
            "x = 1\n"
            "```\n"
            "### Verificación\n"
            "Todas las pruebas pasaron.\n"
        )
        segs = clean_for_speech_segments(raw)
        self.assertEqual(len(segs), 2)
        self.assertEqual(segs[0]["section"], "Qué se corrigió")
        self.assertIn("bloque de código en Python", segs[0]["text"])
        self.assertEqual(segs[1]["section"], "Verificación")
        self.assertIn("Todas las pruebas pasaron.", segs[1]["text"])

    def test_clean_for_speech_segments_labels_paragraphs_without_headings(self) -> None:
        raw = (
            "- **Motor local**: Piper funciona sin internet.\n\n"
            "Segundo bloque normal de texto."
        )
        segs = clean_for_speech_segments(raw)
        self.assertEqual(len(segs), 2)
        self.assertEqual(segs[0]["section"], "Motor local")
        self.assertEqual(segs[1]["section"], "Párrafo 2")


if __name__ == "__main__":
    unittest.main()
