from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from cleaner import clean_for_speech_segments
from config import load_config, load_state, save_state
from paths import MCP_PID_FILE, PID_FILE, append_log
from process_ctl import is_pid_running, send_mcp_command, spawn_speaker, stop_playback
from transcript import extract_last_assistant_reply


def _resolve_engine_voice(cfg: dict) -> tuple[str, str]:
    engine_name = str(cfg.get("engine") or "piper")
    if engine_name == "edge":
        return "edge", str(cfg.get("edge_voice") or "es-MX-DaliaNeural")
    return "piper", str(cfg.get("voice") or "es_MX-claude-high")


def _handle_pre_invocation(payload: dict) -> None:
    cfg = load_config()
    state = load_state()
    conversation_id = str(payload.get("conversationId") or "")
    transcript_path = str(payload.get("transcriptPath") or "")
    last_user_input = str(payload.get("lastUserInput") or "")
    prev_user_input = str(state.get("last_user_input") or "")

    # Track the conversation and transcript the user most recently interacted with
    state_changed = False
    if conversation_id and state.get("focused_conversation_id") != conversation_id:
        state["focused_conversation_id"] = conversation_id
        state_changed = True
    if transcript_path and state.get("focused_transcript_path") != transcript_path:
        state["focused_transcript_path"] = transcript_path
        state_changed = True
    if state_changed:
        save_state(state)

    if not cfg.get("interrupt_on_new_prompt", True):
        return
    if not PID_FILE.is_file() and not MCP_PID_FILE.is_file():
        return

    prev_conversation_id = str(state.get("last_conversation_id") or "")
    if prev_conversation_id and conversation_id and conversation_id != prev_conversation_id:
        return

    initial_num_steps = payload.get("initialNumSteps", -1)
    try:
        initial_steps_int = int(initial_num_steps)
    except (TypeError, ValueError):
        initial_steps_int = -1

    try:
        prev_spoken_step = int(state.get("last_spoken_step", -1))
    except (TypeError, ValueError):
        prev_spoken_step = -1

    if (last_user_input and last_user_input != prev_user_input) or (
        initial_steps_int > prev_spoken_step >= 0
    ):
        send_mcp_command({"action": "stop"})
        stop_playback()


def _speak_from_payload(payload: dict, *, action: str, is_stop: bool = False) -> None:
    cfg = load_config()
    conversation_id = str(payload.get("conversationId") or "")
    state = load_state()

    if not cfg.get("enabled", True):
        if is_stop and cfg.get("completion_chime", True):
            send_mcp_command({"action": "chime", "kind": "done"})
        return

    focused_id = str(state.get("focused_conversation_id") or "")
    if (
        cfg.get("only_active_chat", False)
        and focused_id
        and conversation_id
        and conversation_id != focused_id
    ):
        if is_stop and cfg.get("completion_chime", True):
            send_mcp_command({"action": "chime", "kind": "bg_done"})
        return

    transcript_path = str(payload.get("transcriptPath") or "")
    extracted = extract_last_assistant_reply(transcript_path)
    if extracted is None:
        return

    step_index, raw_content = extracted

    spoken_steps = state.get("spoken_steps")
    if not isinstance(spoken_steps, dict):
        spoken_steps = {}
    raw_prev_step = (
        spoken_steps.get(conversation_id, -1)
        if conversation_id and conversation_id in spoken_steps
        else (
            state.get("last_spoken_step", -1)
            if conversation_id and state.get("last_conversation_id") == conversation_id
            else -1
        )
    )
    try:
        prev_spoken_step = int(raw_prev_step)
    except (TypeError, ValueError):
        prev_spoken_step = -1

    if conversation_id and step_index >= 0 and step_index <= prev_spoken_step:
        return

    segments = clean_for_speech_segments(
        raw_content,
        max_chars=int(cfg.get("max_chars", 3500)),
        announce_code_blocks=bool(cfg.get("announce_code_blocks", True)),
        brief=bool(cfg.get("brief_mode", False)),
        brief_threshold_chars=int(cfg.get("brief_threshold_chars", 600)),
    )
    cleaned = " ".join(s["text"] for s in segments).strip()
    if not cleaned:
        return

    if conversation_id:
        spoken_steps[conversation_id] = step_index
        if len(spoken_steps) > 30:
            for old_key in list(spoken_steps.keys())[:-30]:
                spoken_steps.pop(old_key, None)

    state["last_conversation_id"] = conversation_id
    state["last_spoken_step"] = step_index
    state["spoken_steps"] = spoken_steps
    state["last_user_input"] = str(payload.get("lastUserInput") or "")
    state["last_transcript_path"] = transcript_path
    if conversation_id and not state.get("focused_conversation_id"):
        state["focused_conversation_id"] = conversation_id
    if transcript_path and not state.get("focused_transcript_path"):
        state["focused_transcript_path"] = transcript_path
    save_state(state)

    engine_name, voice_name = _resolve_engine_voice(cfg)
    sent = send_mcp_command(
        {
            "action": action,
            "text": cleaned,
            "segments": segments,
            "engine": engine_name,
            "voice": voice_name,
            "speed": float(cfg.get("speed", 1.1)),
            "conversation_id": conversation_id,
            "step_index": step_index,
            "transcript_path": transcript_path,
        }
    )
    if not sent:
        if action == "enqueue" and is_pid_running():
            return
        spawn_speaker(
            cleaned,
            engine=engine_name,
            voice=voice_name,
            speed=float(cfg.get("speed", 1.1)),
            volume=float(cfg.get("volume", 1.0)),
        )


def _handle_post_invocation(payload: dict) -> None:
    cfg = load_config()
    if not cfg.get("read_progress_updates", True):
        return
    _speak_from_payload(payload, action="enqueue")


def _handle_stop(payload: dict) -> None:
    termination_reason = str(payload.get("terminationReason") or "")
    if termination_reason and termination_reason != "NO_TOOL_CALL":
        return
    _speak_from_payload(payload, action="speak", is_stop=True)


def main() -> int:
    event_name = ""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
        event_name = str(payload.get("hookEventName") or "")

        if event_name == "PreInvocation":
            _handle_pre_invocation(payload)
        elif event_name == "PostInvocation":
            _handle_post_invocation(payload)
        elif event_name == "Stop":
            _handle_stop(payload)
    except Exception as exc:
        append_log(f"hook.py ({event_name or 'unknown'}) error: {exc!r}")

    if event_name in ("PreInvocation", "PostInvocation"):
        sys.stdout.write("{}\n")
    else:
        sys.stdout.write('{"decision": "allow"}\n')
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
