from __future__ import annotations

import ctypes
import json
import os
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

from paths import (
    INBOX_FILE,
    MCP_PID_FILE,
    PID_FILE,
    PLUGIN_ROOT,
    SPEECH_FILE,
    WIDGET_PID_FILE,
    append_log,
    get_python_exe,
)

_PROCESS_TERMINATE = 0x0001
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_SYNCHRONIZE = 0x00100000
_STILL_ACTIVE = 259


def _read_pid_file(path: Path) -> int | None:
    if not path.is_file():
        return None
    try:
        raw = path.read_text(encoding="utf-8").strip()
        pid = int(raw)
        return pid if pid > 0 else None
    except (OSError, ValueError):
        return None


def is_pid_running(pid: int | None = None, *, pid_file: Path = PID_FILE) -> bool:
    target = pid if pid is not None else _read_pid_file(pid_file)
    if target is None:
        return False

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(
        _PROCESS_QUERY_LIMITED_INFORMATION | _SYNCHRONIZE,
        False,
        target,
    )
    if not handle:
        return False
    try:
        exit_code = wintypes.DWORD()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
        return bool(ok) and exit_code.value == _STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def is_mcp_server_running() -> bool:
    return is_pid_running(pid_file=MCP_PID_FILE)


def is_widget_running() -> bool:
    return is_pid_running(pid_file=WIDGET_PID_FILE)


def _detached_creationflags() -> int:
    return (
        getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    )


def launch_floating_widget() -> bool:
    """Launch floating_widget.py detached if not already running or suppressed."""
    if os.environ.get("GRAVYVOZ_NO_WIDGET") == "1":
        return False
    if is_widget_running():
        return False

    python_exe = get_python_exe(windowless=True)
    widget_script = PLUGIN_ROOT / "scripts" / "floating_widget.py"
    if not widget_script.is_file():
        return False

    try:
        subprocess.Popen(
            [str(python_exe), str(widget_script)],
            cwd=str(PLUGIN_ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=_detached_creationflags(),
        )
        return True
    except OSError as exc:
        append_log(f"launch_floating_widget error: {exc!r}")
        return False


def _terminate_pid_file(path: Path, label: str) -> bool:
    pid = _read_pid_file(path)
    stopped = False

    if pid is not None:
        try:
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(_PROCESS_TERMINATE, False, pid)
            if handle:
                try:
                    if kernel32.TerminateProcess(handle, 1):
                        stopped = True
                finally:
                    kernel32.CloseHandle(handle)
        except OSError as exc:
            append_log(f"{label} error for pid={pid}: {exc}")

    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass

    return stopped


def close_floating_widget() -> bool:
    return _terminate_pid_file(WIDGET_PID_FILE, "close_floating_widget")


def send_mcp_command(command: dict) -> bool:
    """Send a command to the running MCP server via atomic INBOX_FILE write."""
    if not is_mcp_server_running():
        return False
    try:
        INBOX_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = {"id": time.time_ns(), **command}
        tmp_path = INBOX_FILE.with_suffix(".tmp")
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(INBOX_FILE)
        return True
    except OSError as exc:
        append_log(f"send_mcp_command error: {exc!r}")
        return False


def stop_playback() -> bool:
    """Terminate the detached speaker.py process if running and remove PID_FILE."""
    return _terminate_pid_file(PID_FILE, "stop_playback")


def spawn_speaker(
    text: str,
    *,
    engine: str | None = None,
    voice: str | None = None,
    speed: float | None = None,
    volume: float | None = None,
) -> None:
    """Stop any previous playback and launch speaker.py detached."""
    stop_playback()
    SPEECH_FILE.parent.mkdir(parents=True, exist_ok=True)
    SPEECH_FILE.write_text(text, encoding="utf-8")

    python_exe = get_python_exe(windowless=True)
    speaker_script = PLUGIN_ROOT / "scripts" / "speaker.py"

    cmd = [str(python_exe), str(speaker_script), "--file", str(SPEECH_FILE)]
    if engine:
        cmd.extend(["--engine", engine])
    if voice:
        cmd.extend(["--voice", voice])
    if speed is not None:
        cmd.extend(["--speed", str(speed)])
    if volume is not None:
        cmd.extend(["--volume", str(volume)])

    subprocess.Popen(
        cmd,
        cwd=str(PLUGIN_ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=_detached_creationflags(),
    )
