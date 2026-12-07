from __future__ import annotations

import re
import urllib.parse
from pathlib import PurePosixPath, PureWindowsPath

_LANG_SPOKEN_NAMES = {
    "py": "Python",
    "python": "Python",
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "tsx": "TypeScript",
    "jsx": "JavaScript",
    "sh": "consola",
    "bash": "consola",
    "zsh": "consola",
    "powershell": "PowerShell",
    "ps1": "PowerShell",
    "pwsh": "PowerShell",
    "cmd": "consola",
    "bat": "consola",
    "json": "JSON",
    "jsonc": "JSON",
    "yaml": "YAML",
    "yml": "YAML",
    "html": "HTML",
    "css": "CSS",
    "sql": "SQL",
    "md": "Markdown",
    "markdown": "Markdown",
    "text": "texto",
    "txt": "texto",
}

_FENCED_CODE_RE = re.compile(r"```([^\r\n`]*)\r?\n[\s\S]*?```", re.MULTILINE)
_UNCLOSED_FENCE_RE = re.compile(r"```([^\r\n`]*)\r?\n[\s\S]*$", re.MULTILINE)
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")
_PLUGIN_CARD_RE = re.compile(r"<plugin-card\b[^>]*>[\s\S]*?</plugin-card>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"</?([a-zA-Z][a-zA-Z0-9:-]*)\b[^>]*>")
_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL_RE = re.compile(r"(?:https?|file)://[^\s<>)\"']+")
_WIN_PATH_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z]:(?:\\|/)[^\s`\"'<>|*?()\[\]{},;]+)")
_UNIX_PATH_RE = re.compile(r"(?<![A-Za-z0-9_:])(/(?:[A-Za-z0-9._-]+/)+[A-Za-z0-9._-]+)")
_INLINE_CODE_RE = re.compile(r"`([^`\r\n]+)`")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_BLOCKQUOTE_RE = re.compile(r"^\s{0,3}>\s?")
_HR_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")
_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.+)$")
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000FE00-\U0000FE0F"
    "\u200d"
    "]+",
    flags=re.UNICODE,
)
_UI_SYMBOL_CHARS = (
    "\u25A0-\u25FF"  # Geometric shapes (◂ ▸ ▾ ● ○ ■ ▶)
    "\u23EE-\u23FA"  # Media control symbols (⏸ ⏹ ⏭ ⏮)
    "\u22EE"         # Vertical ellipsis (⋮)
    "\u2713-\u2718"  # Checkmarks & crosses (✓ ✔ ✕ ✖ ✘)
    "\u2022\u00B7\u00A7"  # Bullet, middle dot, section sign
)
_UI_ICON_GROUP_RE = re.compile(
    rf"[{_UI_SYMBOL_CHARS}]+(?:\s*(?:/|→|➔|➜|↔)\s*[{_UI_SYMBOL_CHARS}]+)*"
)


def _format_url(match: re.Match[str]) -> str:
    raw = match.group(0)
    trimmed = raw.rstrip(".,:;!?")
    suffix = raw[len(trimmed):]
    if trimmed.lower().startswith("file://"):
        name = PurePosixPath(trimmed[7:]).name
        return (name + suffix) if name else suffix
    try:
        parsed = urllib.parse.urlsplit(trimmed)
    except ValueError:
        return suffix
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path_parts = [p for p in (parsed.path or "").split("/") if p]
    if host == "github.com" and len(path_parts) >= 2:
        return f"{path_parts[0]}/{path_parts[1]}{suffix}"
    if host:
        return f"{host}{suffix}"
    return suffix


def _format_code_announcement(lang: str, announce: bool) -> str:
    if not announce:
        return " "
    cleaned = lang.strip().lower()
    if not cleaned:
        return " Hay un bloque de código. "
    spoken = _LANG_SPOKEN_NAMES.get(cleaned, cleaned if len(cleaned) <= 18 else "")
    if spoken:
        return f" Hay un bloque de código en {spoken}. "
    return " Hay un bloque de código. "


def _split_table_cells(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _convert_tables(text: str) -> str:
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        if (
            i + 1 < n
            and "|" in lines[i]
            and _TABLE_SEP_RE.match(lines[i + 1])
        ):
            header = _split_table_cells(lines[i])
            i += 2
            rows: list[list[str]] = []
            while i < n and "|" in lines[i] and lines[i].strip():
                if not _TABLE_SEP_RE.match(lines[i]):
                    rows.append(_split_table_cells(lines[i]))
                i += 1

            if not rows:
                continue
            if len(rows) > 6:
                out.append("Hay una tabla con datos en el chat.")
                continue

            spoken_rows: list[str] = []
            for row in rows:
                parts: list[str] = []
                for idx, val in enumerate(row):
                    val_clean = val.strip()
                    if not val_clean:
                        continue
                    if idx < len(header) and header[idx].strip():
                        parts.append(f"{header[idx].strip()}: {val_clean}")
                    else:
                        parts.append(val_clean)
                if parts:
                    spoken_rows.append(", ".join(parts) + ".")
            if spoken_rows:
                out.append(" ".join(spoken_rows))
            continue

        out.append(lines[i])
        i += 1

    return "\n".join(out)


def _basename_win(match: re.Match[str]) -> str:
    raw = match.group(1)
    trimmed = raw.rstrip(".,:;!?")
    suffix = raw[len(trimmed):]
    name = PureWindowsPath(trimmed).name or trimmed
    return name + suffix


def _basename_unix(match: re.Match[str]) -> str:
    raw = match.group(1)
    trimmed = raw.rstrip(".,:;!?")
    suffix = raw[len(trimmed):]
    name = PurePosixPath(trimmed).name or trimmed
    return name + suffix


def _replace_inline_code(match: re.Match[str]) -> str:
    inner = match.group(1).strip()
    if len(inner) > 80:
        return "un comando"
    return inner


def _ensure_terminal_punct(line: str) -> str:
    s = line.strip()
    if not s:
        return ""
    if s[-1] in ".!?:;…":
        return s
    return s + "."


def _truncate_at_sentence(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    suffix = " El resto continúa en el chat."
    budget = max(80, max_chars - len(suffix))
    snippet = text[:budget]
    last_end = max(snippet.rfind(". "), snippet.rfind("! "), snippet.rfind("? "))
    if last_end >= budget // 2:
        snippet = snippet[: last_end + 1]
    else:
        last_space = snippet.rfind(" ")
        if last_space > 0:
            snippet = snippet[:last_space]
        snippet = snippet.rstrip(" ,;:-") + "."
    return snippet.strip() + suffix


def clean_for_speech(
    text: str,
    *,
    max_chars: int = 3500,
    announce_code_blocks: bool = True,
) -> str:
    if not text or not text.strip():
        return ""

    # 1. Replace fenced code blocks before table/line processing
    cleaned = _FENCED_CODE_RE.sub(
        lambda m: _format_code_announcement(m.group(1), announce_code_blocks),
        text,
    )
    cleaned = _UNCLOSED_FENCE_RE.sub(
        lambda m: _format_code_announcement(m.group(1), announce_code_blocks),
        cleaned,
    )

    # 2. Convert or summarize Markdown tables
    cleaned = _convert_tables(cleaned)

    # 3. Remove plugin cards & HTML tags (keeping inner text of normal tags)
    cleaned = _PLUGIN_CARD_RE.sub(" ", cleaned)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)

    # 4. Images, links, and bare URLs
    cleaned = _IMAGE_RE.sub(" ", cleaned)
    cleaned = _LINK_RE.sub(r"\1", cleaned)
    cleaned = _URL_RE.sub(_format_url, cleaned)

    # 5. Simplify absolute file paths to basename
    cleaned = _WIN_PATH_RE.sub(_basename_win, cleaned)
    cleaned = _UNIX_PATH_RE.sub(_basename_unix, cleaned)

    # 6. Inline code backticks
    cleaned = _INLINE_CODE_RE.sub(_replace_inline_code, cleaned)

    # 7. Strip Markdown emphasis / strikethrough markers
    cleaned = cleaned.replace("**", "").replace("__", "").replace("~~", "")
    cleaned = re.sub(r"(?<!\w)[*_]([^*_]+)[*_](?!\w)", r"\1", cleaned)

    # 8. Process line-by-line for headings, blockquotes, rules, and bullets
    processed_lines: list[str] = []
    for raw_line in cleaned.splitlines():
        line = _BLOCKQUOTE_RE.sub("", raw_line).strip()
        if not line:
            continue
        if _HR_RE.match(line):
            continue

        heading_match = _HEADING_RE.match(line)
        if heading_match:
            processed_lines.append(_ensure_terminal_punct(heading_match.group(1)))
            continue

        bullet_match = _BULLET_RE.match(line)
        if bullet_match:
            processed_lines.append(_ensure_terminal_punct(bullet_match.group(1)))
            continue

        processed_lines.append(line)

    cleaned = " ".join(processed_lines)

    # 9. Strip emojis/UI icons, convert arrows, and normalize whitespace / punctuation
    cleaned = _EMOJI_RE.sub(" ", cleaned)
    cleaned = _UI_ICON_GROUP_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s*↔\s*(?=[iIíÍ]|[hH][iIíÍ])", " e ", cleaned)
    cleaned = re.sub(r"\s*↔\s*", " y ", cleaned)
    cleaned = re.sub(r"\s*(?:→|➔|➜)\s*", ": ", cleaned)
    cleaned = re.sub(r"\(\s*\)", "", cleaned)
    cleaned = re.sub(r"\s+([.,!?;:])", r"\1", cleaned)
    cleaned = re.sub(r"\.{2,}", ".", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    if not cleaned:
        return ""

    return _truncate_at_sentence(cleaned, max_chars)


_BOLD_LINE_RE = re.compile(r"^\s*\*\*([^*\r\n]{2,60})\*\*\s*:?\s*$")
_BOLD_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\*\*([^*\r\n]{2,50})\*\*\s*(?:[:—–-]|$)")


def _clean_section_label(raw: str, max_len: int = 38) -> str:
    label = _LINK_RE.sub(r"\1", raw)
    label = label.replace("**", "").replace("__", "").replace("`", "")
    label = _HTML_TAG_RE.sub(" ", label)
    label = _EMOJI_RE.sub(" ", label)
    label = re.sub(r"\s+", " ", label).strip(" :-—–#")
    if len(label) <= max_len:
        return label
    return label[: max_len - 1].rstrip() + "…"


_SENTENCE_END_RE = re.compile(r"(?<=[.!?…])\s+")


def _split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END_RE.split(text.strip()) if s.strip()]


def summarize_segments_brief(
    segments: list[dict[str, str]],
    *,
    threshold_chars: int = 600,
) -> list[dict[str, str]]:
    """Condense long multi-section replies into intro + section highlights + closing line."""
    if not segments:
        return []
    total_chars = sum(len(s.get("text", "")) for s in segments)
    if total_chars <= max(200, int(threshold_chars)):
        return segments

    brief_out: list[dict[str, str]] = []
    seen_texts: set[str] = set()

    # 1. Opening highlight (up to 2 short sentences / 220 chars)
    first = segments[0]
    first_sents = _split_sentences(first["text"])
    opening = first_sents[0] if first_sents else first["text"][:220]
    if len(first_sents) > 1 and len(opening) + len(first_sents[1]) <= 220:
        opening = f"{opening} {first_sents[1]}"
    brief_out.append({"section": first.get("section", ""), "text": opening})
    seen_texts.add(opening)

    # 2. Middle section highlights (up to 5 sections)
    middle_limit = 5
    added_middle = 0
    for seg in segments[1:-1] if len(segments) > 2 else []:
        if added_middle >= middle_limit:
            break
        sec = seg.get("section", "").strip()
        sents = _split_sentences(seg["text"])
        if not sents:
            continue
        snippet = sents[0]
        if len(sents) > 1 and sec and snippet.rstrip(".!?:").lower() == sec.lower():
            snippet = f"{snippet} {sents[1]}"
        if len(snippet) > 150:
            snippet = _truncate_at_sentence(snippet, 150).replace(" El resto continúa en el chat.", "")
        if snippet and snippet not in seen_texts:
            brief_out.append({"section": sec, "text": snippet})
            seen_texts.add(snippet)
            added_middle += 1

    # 3. Closing sentence / question from the final segment
    if len(segments) >= 2:
        last = segments[-1]
        last_sents = _split_sentences(last["text"])
        if last_sents:
            closing = last_sents[-1]
            if len(last_sents) >= 2 and len(closing) < 65:
                closing = f"{last_sents[-2]} {closing}"
            if len(closing) > 220:
                closing = _truncate_at_sentence(closing, 220).replace(" El resto continúa en el chat.", "")
            if closing and closing not in seen_texts:
                brief_out.append({"section": last.get("section", ""), "text": closing})
                seen_texts.add(closing)
    elif len(first_sents) >= 3:
        closing = first_sents[-1]
        if closing not in seen_texts:
            brief_out.append({"section": first.get("section", ""), "text": closing})

    return brief_out


def clean_for_speech_segments(
    text: str,
    *,
    max_chars: int = 3500,
    announce_code_blocks: bool = True,
    brief: bool = False,
    brief_threshold_chars: int = 600,
) -> list[dict[str, str]]:
    """Split Markdown into cleaned speech segments tagged with their section/block label."""
    if not text or not text.strip():
        return []

    raw_sections: list[tuple[str, list[str]]] = []
    current_label = ""
    current_lines: list[str] = []
    has_explicit_headings = False
    in_fence = False

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            current_lines.append(line)
            continue

        if not in_fence:
            h_match = _HEADING_RE.match(line)
            b_match = _BOLD_LINE_RE.match(line) if h_match is None else None
            if h_match is not None or b_match is not None:
                if current_lines:
                    raw_sections.append((current_label, current_lines))
                    current_lines = []
                raw_title = h_match.group(1) if h_match is not None else b_match.group(1)
                current_label = _clean_section_label(raw_title)
                has_explicit_headings = True
                current_lines.append(line)
                continue

        current_lines.append(line)

    if current_lines:
        raw_sections.append((current_label, current_lines))

    # If there were no headings, split by blank-line paragraphs for subtle block reference
    if not has_explicit_headings:
        para_sections: list[tuple[str, list[str]]] = []
        buf: list[str] = []
        in_fence = False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("```"):
                in_fence = not in_fence
                buf.append(line)
                continue
            if not in_fence and not stripped:
                if buf:
                    para_sections.append(("", buf))
                    buf = []
                continue
            buf.append(line)
        if buf:
            para_sections.append(("", buf))

        labeled_paras: list[tuple[str, list[str]]] = []
        multi = len(para_sections) > 1
        for idx, (_, lines_block) in enumerate(para_sections, start=1):
            first_non_empty = next((ln for ln in lines_block if ln.strip()), "")
            bb = _BOLD_BULLET_RE.match(first_non_empty)
            if bb:
                label = _clean_section_label(bb.group(1))
            elif multi:
                label = f"Párrafo {idx}"
            else:
                label = ""
            labeled_paras.append((label, lines_block))
        raw_sections = labeled_paras

    segments: list[dict[str, str]] = []
    remaining = max(200, int(max_chars))
    for label, lines_block in raw_sections:
        if remaining <= 0:
            break
        block_raw = "\n".join(lines_block)
        cleaned = clean_for_speech(
            block_raw,
            max_chars=max(200, remaining) if remaining >= 200 else 200,
            announce_code_blocks=announce_code_blocks,
        )
        if not cleaned:
            continue
        if len(cleaned) > remaining:
            cleaned = _truncate_at_sentence(cleaned, max(80, remaining))
            segments.append({"section": label, "text": cleaned})
            break
        segments.append({"section": label, "text": cleaned})
        remaining -= len(cleaned) + 1

    if brief:
        return summarize_segments_brief(segments, threshold_chars=brief_threshold_chars)
    return segments
