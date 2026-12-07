from __future__ import annotations

import re
from typing import Literal

EDGE_ENGLISH_VOICES = [
    {"id": "en-US-AndrewNeural", "label": "Inglés EE.UU. — Andrew (Masculina)"},
    {"id": "en-US-AriaNeural", "label": "Inglés EE.UU. — Aria (Femenina)"},
    {"id": "en-US-EmmaNeural", "label": "Inglés EE.UU. — Emma (Femenina)"},
    {"id": "en-US-BrianNeural", "label": "Inglés EE.UU. — Brian (Masculina)"},
    {"id": "en-GB-SoniaNeural", "label": "Inglés R.U. — Sonia (Femenina)"},
]

_SPANISH_CHARS_RE = re.compile(r"[áéíóúüñ¿¡ÁÉÍÓÚÜÑ]")
_WORD_RE = re.compile(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ']+")

_ES_WORDS = {
    "el", "la", "los", "las", "de", "del", "que", "y", "en", "para", "con", "por",
    "una", "uno", "unos", "unas", "es", "son", "está", "están", "pero", "como",
    "todo", "todas", "todos", "sin", "ahora", "listo", "puedes", "puede", "también",
    "aquí", "archivo", "archivos", "pruebas", "cambios", "voz", "lectura", "panel",
    "botón", "desde", "cuando", "sobre", "entre", "más", "solo", "hace", "hacer",
    "se", "su", "sus", "al", "lo", "le", "les", "te", "tu", "mi", "este", "esta",
    "estos", "estas", "ese", "esa", "hay", "ya", "sí", "muy", "bien", "nuevo",
    "nueva", "agregó", "corrigió", "pasaron", "verificación", "servidor", "local",
}

_EN_WORDS = {
    "the", "and", "for", "with", "that", "this", "have", "has", "had", "from",
    "are", "was", "were", "will", "would", "could", "should", "next", "now",
    "updated", "created", "running", "tests", "files", "file", "into", "your",
    "you", "can", "not", "all", "been", "being", "their", "there", "here",
    "which", "when", "where", "what", "how", "about", "after", "before", "only",
    "also", "just", "done", "ready", "added", "fixed", "changed", "check",
    "using", "build", "passed", "failed", "error", "warning", "i've", "i'm",
    "it's", "don't", "we're", "they're", "let's", "make", "sure", "then", "than",
}


def detect_language(text: str) -> Literal["es", "en"]:
    """Heuristic fast detector distinguishing Spanish vs English chunks."""
    if not text or not text.strip():
        return "es"

    es_accent_hits = len(_SPANISH_CHARS_RE.findall(text))
    words = [w.lower() for w in _WORD_RE.findall(text)]
    if not words:
        return "es"

    es_score = es_accent_hits * 2.5
    en_score = 0.0

    for w in words:
        if w in _ES_WORDS:
            es_score += 1.0
        if w in _EN_WORDS:
            en_score += 1.0

    # Require a clear English margin so short technical Spanish phrases stay Spanish
    if en_score >= 2.0 and en_score > es_score * 1.35:
        return "en"
    return "es"
