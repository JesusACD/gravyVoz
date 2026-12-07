from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from paths import ANTIGRAVITY_BRAIN_DIR


def _resolve_transcript_file(transcript_path: str) -> Path | None:
    if not transcript_path:
        return None
    primary = Path(transcript_path)
    full_sibling = primary.with_name("transcript_full.jsonl")
    if full_sibling.is_file():
        return full_sibling
    if primary.is_file():
        return primary
    return None


def _is_model_reply(rec: dict) -> bool:
    rec_type = rec.get("type")
    rec_role = rec.get("role")
    return (
        (rec.get("source") == "MODEL" and rec_type == "PLANNER_RESPONSE")
        or rec_role == "assistant"
    )


def extract_last_assistant_reply(transcript_path: str) -> tuple[int, str] | None:
    """Return (step_index, content) for the most recent assistant reply in the current turn."""
    target = _resolve_transcript_file(transcript_path)
    if target is None:
        return None

    try:
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None

    for raw_line in reversed(lines):
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue

        rec_type = rec.get("type")
        rec_role = rec.get("role")
        if rec_type == "USER_INPUT" or rec_role == "user":
            break

        if not _is_model_reply(rec):
            continue

        content = rec.get("content")
        if isinstance(content, str) and content.strip():
            raw_idx = rec.get("step_index", -1)
            try:
                step_index = int(raw_idx)
            except (TypeError, ValueError):
                step_index = -1
            return (step_index, content)

    return None


def find_latest_transcript_path(
    preferred_path: str = "",
    *,
    brain_dir: Path | None = None,
) -> Path | None:
    """Find the most recently modified Antigravity transcript (preferring transcript_full.jsonl)."""
    candidates: list[Path] = []
    preferred = _resolve_transcript_file(preferred_path)
    if preferred is not None:
        candidates.append(preferred)

    search_root = brain_dir if brain_dir is not None else ANTIGRAVITY_BRAIN_DIR
    if search_root.is_dir():
        for conv_dir in search_root.iterdir():
            if not conv_dir.is_dir():
                continue
            logs_dir = conv_dir / ".system_generated" / "logs"
            if not logs_dir.is_dir():
                continue
            full = logs_dir / "transcript_full.jsonl"
            compact = logs_dir / "transcript.jsonl"
            if full.is_file():
                candidates.append(full)
            elif compact.is_file():
                candidates.append(compact)

    if not candidates:
        return None

    def _score(path: Path) -> tuple[float, int]:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        is_full = 1 if path.name == "transcript_full.jsonl" else 0
        return (mtime, is_full)

    return max(candidates, key=_score)


def find_conversation_id_for_window_title(
    window_title: str,
    *,
    timeout: float = 0.5,
) -> str:
    """Match an Antigravity window title against ConversationService titles when available."""
    title_low = (window_title or "").strip().lower()
    if not title_low:
        return ""

    ls_addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not ls_addr or not csrf:
        return ""

    url = f"http://{ls_addr}/product.v1.ConversationService/ListConversations"
    req = urllib.request.Request(
        url,
        data=b'{"pageSize": 30}',
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": csrf,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except (OSError, ValueError, urllib.error.URLError):
        return ""

    conversations = data.get("conversations") if isinstance(data, dict) else None
    if not isinstance(conversations, list):
        return ""

    best_id = ""
    best_len = 0
    for conv in conversations:
        if not isinstance(conv, dict):
            continue
        conv_id = str(conv.get("id") or "").strip()
        ann = conv.get("annotations")
        conv_title = str(ann.get("title") or "").strip() if isinstance(ann, dict) else ""
        if not conv_id or len(conv_title) < 3:
            continue
        if conv_title.lower() in title_low and len(conv_title) > best_len:
            best_id = conv_id
            best_len = len(conv_title)
    return best_id


def resolve_active_transcript_path(
    preferred_path: str = "",
    state: dict | None = None,
    *,
    window_title: str = "",
    brain_dir: Path | None = None,
) -> str:
    """Resolve the best transcript path for the active/focused Antigravity conversation."""
    explicit = _resolve_transcript_file(preferred_path)
    if explicit is not None:
        return str(explicit)

    search_root = brain_dir if brain_dir is not None else ANTIGRAVITY_BRAIN_DIR
    if window_title:
        matched_id = find_conversation_id_for_window_title(window_title)
        if matched_id:
            logs_dir = search_root / matched_id / ".system_generated" / "logs"
            for name in ("transcript_full.jsonl", "transcript.jsonl"):
                candidate = logs_dir / name
                if candidate.is_file():
                    return str(candidate)

    st = state if isinstance(state, dict) else {}
    focused_tp = _resolve_transcript_file(str(st.get("focused_transcript_path") or ""))
    if focused_tp is not None:
        return str(focused_tp)

    focused_id = str(st.get("focused_conversation_id") or "").strip()
    if focused_id:
        logs_dir = search_root / focused_id / ".system_generated" / "logs"
        for name in ("transcript_full.jsonl", "transcript.jsonl"):
            candidate = logs_dir / name
            if candidate.is_file():
                return str(candidate)

    latest = find_latest_transcript_path(brain_dir=search_root)
    if latest is not None:
        return str(latest)

    fallback = _resolve_transcript_file(str(st.get("last_transcript_path") or ""))
    return str(fallback) if fallback is not None else ""


def _format_relative_age(mtime: float, now: float | None = None) -> str:
    if mtime <= 0:
        return ""
    ref = time.time() if now is None else now
    diff = max(0, int(ref - mtime))
    if diff < 90:
        return "ahora"
    mins = diff // 60
    if mins < 60:
        return f"{mins}m"
    hours = mins // 60
    if hours < 24:
        return f"{hours}h"
    days = hours // 24
    return f"{days}d"


def _clean_user_prompt_label(raw_content: str) -> str:
    text = raw_content or ""
    m = re.search(r"<USER_REQUEST>\s*([\s\S]*?)\s*</USER_REQUEST>", text, re.IGNORECASE)
    if m:
        text = m.group(1)
    else:
        text = re.sub(r"<ADDITIONAL_METADATA>[\s\S]*?</ADDITIONAL_METADATA>", " ", text, flags=re.IGNORECASE)
        text = re.sub(r"<USER_SETTINGS_CHANGE>[\s\S]*?</USER_SETTINGS_CHANGE>", " ", text, flags=re.IGNORECASE)
        text = re.sub(r"</?[A-Z0-9_]+>", " ", text)
    text = re.sub(r"^\s*/[a-zA-Z0-9_-]+\s+", "", text)
    compact = re.sub(r"\s+", " ", text).strip()
    if not compact:
        return ""
    return compact[:56].rstrip() + "…" if len(compact) > 56 else compact


_PROJECT_PATH_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"[A-Za-z]:[\\/]+(?:Dev|Projects|Workspace|Workspaces|repos|code|src|work)[\\/]+([A-Za-z0-9._-]+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/]+[\\/]+(?:Dev|Projects|Desktop|Documents|repos|code)[\\/]+([A-Za-z0-9._-]+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"/(?:opt|srv|workspace|workspaces)/+([A-Za-z0-9._-]+)",
        re.IGNORECASE,
    ),
)
_IGNORED_PROJECT_NAMES = {"scripts", "tests", "tmp", "temp", "logs", "brain", "antigravity", ".gemini"}


def _extract_project_name(lines: list[str]) -> str:
    """Infer the workspace/project folder name from paths referenced in a transcript."""
    counts: dict[str, int] = {}
    sample = lines[:8] + lines[-40:] if len(lines) > 48 else lines
    for raw_line in sample:
        for pat in _PROJECT_PATH_PATTERNS:
            for match in pat.finditer(raw_line):
                name = match.group(1).strip()
                if len(name) < 2 or name.lower() in _IGNORED_PROJECT_NAMES:
                    continue
                counts[name] = counts.get(name, 0) + 1
    if not counts:
        return ""
    return max(counts.items(), key=lambda item: item[1])[0]


def _extract_conversation_info(path: Path, fallback_id: str) -> tuple[str, str]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return (f"Chat {fallback_id[:8]}", "")

    project = _extract_project_name(lines)
    last_user_label = ""
    for raw_line in reversed(lines):
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue

        if _is_model_reply(rec):
            content = rec.get("content")
            if isinstance(content, str) and content.strip():
                preview = _make_preview(content, max_len=56)
                if preview:
                    return (preview, project)

        if not last_user_label and (rec.get("type") == "USER_INPUT" or rec.get("role") == "user"):
            content = str(rec.get("content") or "").strip()
            if content:
                last_user_label = _clean_user_prompt_label(content)

    return (last_user_label or f"Chat {fallback_id[:8]}", project)


def _fetch_conversation_titles(timeout: float = 0.35) -> dict[str, str]:
    ls_addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not ls_addr or not csrf:
        return {}
    url = f"http://{ls_addr}/product.v1.ConversationService/ListConversations"
    req = urllib.request.Request(
        url,
        data=b'{"pageSize": 30}',
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": csrf,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except (OSError, ValueError, urllib.error.URLError):
        return {}
    titles: dict[str, str] = {}
    convs = data.get("conversations") if isinstance(data, dict) else None
    if isinstance(convs, list):
        for conv in convs:
            if not isinstance(conv, dict):
                continue
            cid = str(conv.get("id") or "").strip()
            ann = conv.get("annotations")
            title = str(ann.get("title") or "").strip() if isinstance(ann, dict) else ""
            if cid and title:
                titles[cid] = title
    return titles


def list_recent_conversations(
    limit: int = 15,
    *,
    brain_dir: Path | None = None,
) -> list[dict]:
    """Return recent Antigravity conversations ordered by newest transcript activity."""
    search_root = brain_dir if brain_dir is not None else ANTIGRAVITY_BRAIN_DIR
    if not search_root.is_dir():
        return []

    found: list[tuple[float, str, Path]] = []
    for conv_dir in search_root.iterdir():
        if not conv_dir.is_dir():
            continue
        logs_dir = conv_dir / ".system_generated" / "logs"
        if not logs_dir.is_dir():
            continue
        full = logs_dir / "transcript_full.jsonl"
        compact = logs_dir / "transcript.jsonl"
        target = full if full.is_file() else (compact if compact.is_file() else None)
        if target is None:
            continue
        try:
            mtime = target.stat().st_mtime
        except OSError:
            mtime = 0.0
        found.append((mtime, conv_dir.name, target))

    found.sort(key=lambda item: item[0], reverse=True)
    titles = _fetch_conversation_titles() if found else {}
    out: list[dict] = []
    for mtime, conv_id, path in found[: max(1, limit)]:
        extracted_label, project = _extract_conversation_info(path, conv_id)
        label = titles.get(conv_id) or extracted_label
        out.append(
            {
                "conversation_id": conv_id,
                "title": label,
                "project": project,
                "age": _format_relative_age(mtime),
                "transcript_path": str(path),
                "updated_at": mtime,
            }
        )
    return out


def _make_preview(content: str, max_len: int = 160) -> str:
    compact = re.sub(r"```[\s\S]*?```", " [código] ", content)
    compact = re.sub(r"[#*_`>|]+", " ", compact)
    compact = re.sub(r"\s+", " ", compact).strip()
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 1].rstrip() + "…"


def list_assistant_messages(
    transcript_path: str = "",
    limit: int = 15,
    *,
    brain_dir: Path | None = None,
) -> tuple[str, list[dict]]:
    """Extract up to `limit` most recent assistant replies (newest first)."""
    target = _resolve_transcript_file(transcript_path)
    if target is None:
        target = find_latest_transcript_path(transcript_path, brain_dir=brain_dir)
    if target is None or not target.is_file():
        return ("", [])

    try:
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return (str(target), [])

    messages: list[dict] = []
    for raw_line in reversed(lines):
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict) or not _is_model_reply(rec):
            continue

        content = rec.get("content")
        if not isinstance(content, str) or not content.strip():
            continue

        raw_idx = rec.get("step_index", -1)
        try:
            step_index = int(raw_idx)
        except (TypeError, ValueError):
            step_index = -1

        messages.append(
            {
                "step_index": step_index,
                "created_at": str(rec.get("created_at") or ""),
                "preview": _make_preview(content),
                "char_count": len(content),
                "content": content,
            }
        )
        if len(messages) >= max(1, limit):
            break

    return (str(target), messages)
