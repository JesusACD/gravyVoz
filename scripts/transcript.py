from __future__ import annotations

import json
import re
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
