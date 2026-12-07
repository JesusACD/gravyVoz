from __future__ import annotations

import json
import re
from pathlib import Path

from paths import PLUGIN_DATA, PRONUNCIATION_FILE

# Terms matched case-sensitively (short uppercase acronyms that could collide with Spanish words)
_DEFAULT_CASE_SENSITIVE: dict[str, str] = {
    "API": "A P I",
    "APIs": "A P Is",
    "CLI": "C L I",
    "GUI": "G U I",
    "UI": "interfaz",
    "UX": "experiencia de usuario",
    "PR": "pull request",
    "PRs": "pull requests",
    "MCP": "M C P",
    "TTS": "T T S",
    "STT": "S T T",
    "URL": "U R L",
    "URLs": "U R Ls",
    "HTTP": "H T T P",
    "HTTPS": "H T T P S",
    "SQL": "S Q L",
    "CSS": "C S S",
    "HTML": "H T M L",
    "PDF": "P D F",
    "SSH": "S S H",
    "JWT": "J W T",
    "SDK": "S D K",
    "IDE": "I D E",
    "DOM": "D O M",
    "CPU": "C P U",
    "GPU": "G P U",
    "RAM": "ram",
    "PID": "P I D",
    "IPC": "I P C",
    "WAV": "uav",
    "MP3": "M P 3",
}

# Terms matched case-insensitively (distinctive tech names)
_DEFAULT_CASE_INSENSITIVE: dict[str, str] = {
    "Antigravity": "Antigráviti",
    "GitHub": "GitJab",
    "JSON": "yeison",
    "JSONL": "yeison ele",
    "README": "ridmi",
    "pytest": "pai test",
    "ONNX": "ónix",
    "npm": "N P M",
    "npx": "N P X",
    "venv": "entorno virtual",
    "stdout": "salida estándar",
    "stdin": "entrada estándar",
    "localhost": "lócal jost",
    "OAuth": "O Auth",
    "TypeScript": "Taip Script",
    "JavaScript": "Yava Script",
    "PowerShell": "Pauer Shel",
}


def load_custom_pronunciations(path: Path = PRONUNCIATION_FILE) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {
                str(k).strip(): str(v).strip()
                for k, v in raw.items()
                if str(k).strip()
            }
    except (OSError, ValueError):
        pass
    return {}


def save_custom_pronunciations(
    custom_map: dict[str, str], path: Path = PRONUNCIATION_FILE
) -> dict[str, str]:
    cleaned = {
        str(k).strip(): str(v).strip()
        for k, v in (custom_map or {}).items()
        if str(k).strip()
    }
    PLUGIN_DATA.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(
        json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp_path.replace(path)
    return cleaned


def _replace_term(text: str, term: str, replacement: str, *, ignore_case: bool) -> str:
    if not term or not replacement:
        return text
    flags = re.IGNORECASE if ignore_case else 0
    pattern = rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])"
    return re.sub(pattern, lambda _: replacement, text, flags=flags)


def apply_pronunciation(
    text: str,
    *,
    lang: str = "es",
    custom_map: dict[str, str] | None = None,
) -> str:
    """Apply Spanish technical pronunciation rules and optional user overrides."""
    if not text or not text.strip():
        return text

    user_rules = custom_map if custom_map is not None else load_custom_pronunciations()
    user_keys_lower = {k.lower() for k in user_rules}

    out = text

    # Built-in phonetic fixes target Spanish TTS engines reading English dev terms
    if lang == "es":
        for term, spoken in _DEFAULT_CASE_SENSITIVE.items():
            if term in user_rules or term.lower() in user_keys_lower:
                continue
            out = _replace_term(out, term, spoken, ignore_case=False)

        for term, spoken in _DEFAULT_CASE_INSENSITIVE.items():
            if term in user_rules or term.lower() in user_keys_lower:
                continue
            out = _replace_term(out, term, spoken, ignore_case=True)

    # Apply explicit user rules (empty string value disables a built-in rule)
    for term, spoken in user_rules.items():
        if not spoken:
            continue
        is_short_upper = len(term) <= 4 and term.isupper()
        out = _replace_term(out, term, spoken, ignore_case=not is_short_upper)

    return out
