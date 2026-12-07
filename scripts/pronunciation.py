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
    "GitHub": "Git Jab",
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


_SPOKEN_EXTENSIONS: dict[str, str] = {
    "py": "pai",
    "ts": "te ese",
    "tsx": "te ese equis",
    "js": "jota ese",
    "jsx": "jota ese equis",
    "json": "yeison",
    "jsonl": "yeison ele",
    "md": "eme de",
    "html": "hache te eme ele",
    "css": "ce ese ese",
    "ps1": "pe ese uno",
    "bat": "bat",
    "sh": "ese hache",
    "sql": "ese cu ele",
    "yaml": "yamel",
    "yml": "yamel",
    "toml": "tomel",
    "xml": "equis eme ele",
    "txt": "te equis te",
    "csv": "ce ese ve",
    "pdf": "pe de efe",
    "svg": "ese ve ge",
    "png": "pe ene ge",
    "jpg": "jota pe ge",
    "jpeg": "jota pe ge",
    "exe": "exe",
    "onnx": "ónix",
    "env": "env",
    "log": "log",
    "ini": "ini",
    "cfg": "ce efe ge",
    "com": "com",
    "org": "org",
    "net": "net",
    "io": "i o",
    "dev": "dev",
    "ai": "a i",
    "app": "app",
}

_GIT_FILES_CHANGED_RE = re.compile(r"\b(\d+)\s+files?\s+changed\b", re.IGNORECASE)
_GIT_DIFF_PAIR_RE = re.compile(r"(?<!\w)\+(\d+)\s*[/,]?\s*-(\d+)(?!\w)")
_GIT_HASH_RE = re.compile(r"(?<![A-Za-z0-9_/-])([0-9a-f]{7,10})(?![A-Za-z0-9_])")
_FILENAME_EXT_RE = re.compile(
    r"(?<![A-Za-z0-9_])([A-Za-z0-9_][A-Za-z0-9_.-]*)\.([A-Za-z0-9]{1,6})(?![A-Za-z0-9_])"
)
_REPO_SLASH_RE = re.compile(r"(?<![A-Za-z0-9_/])([A-Za-z0-9_-]+)/([A-Za-z0-9_-]+)(?![A-Za-z0-9_/])")
_SNAKE_CASE_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+)(?![A-Za-z0-9_])")
_CLI_FLAG_RE = re.compile(r"(?<![A-Za-z0-9-])--([A-Za-z][A-Za-z0-9-]*)")
_EMPTY_CALL_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*(?:\(\)|\[\])")
_CAMEL_BOUNDARY_1_RE = re.compile(r"(?<=[a-z])(?=[A-Z])")
_CAMEL_BOUNDARY_2_RE = re.compile(r"(?<=[A-Z])(?=[A-Z][a-z])")


def _replace_git_hash(match: re.Match[str]) -> str:
    token = match.group(1)
    if any(c.isdigit() for c in token) and any("a" <= c <= "f" for c in token):
        return " ".join(token)
    return token


def _replace_filename_ext(match: re.Match[str]) -> str:
    stem, ext = match.group(1), match.group(2)
    spoken_ext = _SPOKEN_EXTENSIONS.get(ext.lower())
    if not spoken_ext:
        return match.group(0)
    readable_stem = stem.replace("_", " ").replace("-", " ")
    return f"{readable_stem} punto {spoken_ext}"


def _replace_repo_slash(match: re.Match[str]) -> str:
    left, right = match.group(1), match.group(2)
    if left.isdigit() and right.isdigit():
        return match.group(0)
    return f"{left} barra {right}"


def _normalize_spanish_code_and_files(text: str) -> str:
    out = _GIT_FILES_CHANGED_RE.sub(
        lambda m: f"{m.group(1)} {'archivo modificado' if m.group(1) == '1' else 'archivos modificados'}",
        text,
    )
    out = _GIT_DIFF_PAIR_RE.sub(
        lambda m: f"{m.group(1)} líneas agregadas y {m.group(2)} eliminadas",
        out,
    )
    out = _GIT_HASH_RE.sub(_replace_git_hash, out)
    out = _FILENAME_EXT_RE.sub(_replace_filename_ext, out)
    out = _REPO_SLASH_RE.sub(_replace_repo_slash, out)
    return out


def _normalize_spanish_identifiers(text: str) -> str:
    out = _EMPTY_CALL_RE.sub(r"\1", text)
    out = out.replace(" != ", " distinto de ")
    out = out.replace(" == ", " igual a ")
    out = out.replace(" >= ", " mayor o igual a ")
    out = out.replace(" <= ", " menor o igual a ")
    out = out.replace(" => ", " a ").replace(" -> ", " a ")
    out = _CLI_FLAG_RE.sub(lambda m: m.group(1).replace("-", " "), out)
    out = _SNAKE_CASE_RE.sub(lambda m: m.group(1).replace("_", " "), out)
    out = _CAMEL_BOUNDARY_1_RE.sub(" ", out)
    out = _CAMEL_BOUNDARY_2_RE.sub(" ", out)
    return re.sub(r"\s{2,}", " ", out).strip()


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

    if lang == "es":
        out = _normalize_spanish_code_and_files(out)

        # Built-in phonetic fixes target Spanish TTS engines reading English dev terms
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

    if lang == "es":
        out = _normalize_spanish_identifiers(out)

    return out
