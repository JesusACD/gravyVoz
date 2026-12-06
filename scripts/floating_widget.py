from __future__ import annotations

import atexit
import ctypes
from ctypes import wintypes
import json
import os
import sys
import tkinter as tk
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from cleaner import clean_for_speech
from config import load_config, load_state, save_config
from paths import LIVE_STATE_FILE, WIDGET_PID_FILE, append_log
from process_ctl import (
    is_mcp_server_running,
    is_pid_running,
    is_widget_running,
    send_mcp_command,
    spawn_speaker,
    stop_playback,
)
from transcript import extract_last_assistant_reply, list_assistant_messages

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def is_antigravity_window(exe_name: str, title: str) -> bool:
    exe_low = (exe_name or "").strip().lower()
    title_low = (title or "").strip().lower()
    if "antigravity" in exe_low:
        return True
    if exe_low in ("electron.exe", "") and "antigravity" in title_low:
        return True
    return False


def should_show_widget(
    *,
    only_in_antigravity: bool,
    fg_is_antigravity: bool,
    fg_is_self: bool,
    ag_still_visible: bool,
    is_dragging: bool,
) -> bool:
    if not only_in_antigravity or is_dragging:
        return True
    if fg_is_antigravity:
        return True
    if fg_is_self and ag_still_visible:
        return True
    return False


def _enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def get_foreground_window_info() -> tuple[int, int, str, str]:
    """Return (hwnd, pid, exe_basename, window_title) for the active foreground window."""
    try:
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        hwnd = int(u32.GetForegroundWindow() or 0)
        if not hwnd:
            return (0, 0, "", "")

        pid_val = wintypes.DWORD(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
        pid = int(pid_val.value)

        title_buf = ctypes.create_unicode_buffer(512)
        u32.GetWindowTextW(hwnd, title_buf, 512)
        title = title_buf.value or ""

        exe_name = ""
        if pid > 0:
            hproc = k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if hproc:
                try:
                    exe_buf = ctypes.create_unicode_buffer(512)
                    size = wintypes.DWORD(512)
                    if k32.QueryFullProcessImageNameW(hproc, 0, exe_buf, ctypes.byref(size)):
                        exe_name = Path(exe_buf.value).name
                finally:
                    k32.CloseHandle(hproc)

        return (hwnd, pid, exe_name, title)
    except Exception:
        return (0, 0, "", "")


def is_window_visible_and_not_minimized(hwnd: int) -> bool:
    if not hwnd:
        return False
    try:
        u32 = ctypes.windll.user32
        return bool(
            u32.IsWindow(hwnd)
            and u32.IsWindowVisible(hwnd)
            and not u32.IsIconic(hwnd)
        )
    except Exception:
        return False


def get_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    if not hwnd:
        return None
    try:
        rect = wintypes.RECT()
        if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception:
        pass
    return None


def restore_focus_to_window(hwnd: int) -> None:
    if not hwnd:
        return
    try:
        u32 = ctypes.windll.user32
        if is_window_visible_and_not_minimized(hwnd):
            u32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def _read_live_state() -> dict[str, Any]:
    default = {
        "status": "idle",
        "chunk_index": 0,
        "total_chunks": 0,
        "current_text": "",
        "engine": "piper",
        "voice": "",
    }
    if not LIVE_STATE_FILE.is_file():
        return default
    try:
        data = json.loads(LIVE_STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            default.update(data)
    except (OSError, ValueError):
        pass
    return default


class GravyVozFloatingWidget:
    """Always-on-top frameless floating control pill for GravyVoz."""

    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("GravyVoz Control")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.94)
        self.root.configure(bg="#2f3646")

        self._my_pid = os.getpid()
        self._drag_origin_x = 0
        self._drag_origin_y = 0
        self._dragging = False
        self._visible = False
        self._last_ag_hwnd = 0
        self._last_dock_rect: tuple[int, int, int, int] | None = None
        self._pulse_phase = False
        self._caption_visible = False
        self._last_render_key: tuple[Any, ...] | None = None

        self.outer = tk.Frame(self.root, bg="#161922", padx=8, pady=6)
        self.outer.pack(fill="both", expand=True, padx=1, pady=1)

        self.row = tk.Frame(self.outer, bg="#161922")
        self.row.pack(fill="x")

        self.grip = tk.Label(
            self.row,
            text="⋮⋮",
            fg="#64748b",
            bg="#161922",
            font=("Segoe UI", 10, "bold"),
            cursor="fleur",
            padx=2,
        )
        self.grip.pack(side="left")

        self.dot = tk.Label(
            self.row,
            text="●",
            fg="#64748b",
            bg="#161922",
            font=("Segoe UI", 11),
            cursor="fleur",
            padx=3,
        )
        self.dot.pack(side="left")

        self.btn_play_pause = tk.Button(
            self.row,
            text="▶ Leer",
            command=self._on_play_pause,
            bg="#2563eb",
            fg="#ffffff",
            activebackground="#1d4ed8",
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=9,
            pady=3,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )
        self.btn_play_pause.pack(side="left", padx=(3, 4))

        self.btn_stop = tk.Button(
            self.row,
            text="⏹",
            command=self._on_stop,
            bg="#232836",
            fg="#f87171",
            activebackground="#3b2329",
            activeforeground="#fca5a5",
            relief="flat",
            bd=0,
            padx=7,
            pady=3,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )
        self.btn_stop.pack(side="left", padx=(0, 4))

        self.btn_auto = tk.Button(
            self.row,
            text="Auto",
            command=self._on_toggle_auto,
            bg="#1e3a5f",
            fg="#93c5fd",
            activebackground="#2563eb",
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=7,
            pady=3,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.btn_auto.pack(side="left", padx=(0, 4))

        self.btn_engine = tk.Button(
            self.row,
            text="⚡",
            command=self._on_toggle_engine,
            bg="#232836",
            fg="#e2e8f0",
            activebackground="#334155",
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=7,
            pady=3,
            font=("Segoe UI", 9),
            cursor="hand2",
        )
        self.btn_engine.pack(side="left", padx=(0, 4))

        self.btn_close = tk.Button(
            self.row,
            text="×",
            command=self._on_close,
            bg="#161922",
            fg="#64748b",
            activebackground="#232836",
            activeforeground="#e2e8f0",
            relief="flat",
            bd=0,
            padx=5,
            pady=2,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
        )
        self.btn_close.pack(side="left")

        self.caption_label = tk.Label(
            self.outer,
            text="",
            fg="#94a3b8",
            bg="#161922",
            font=("Segoe UI", 8),
            anchor="w",
            justify="left",
            width=44,
        )

        for drag_widget in (self.grip, self.dot):
            drag_widget.bind("<ButtonPress-1>", self._start_drag)
            drag_widget.bind("<B1-Motion>", self._do_drag)
            drag_widget.bind("<ButtonRelease-1>", self._end_drag)

        self._apply_initial_position()
        self.root.withdraw()
        self._poll()

    def _apply_initial_position(self) -> None:
        self.root.update_idletasks()
        w = self.root.winfo_reqwidth()
        h = self.root.winfo_reqheight()
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()

        cfg = load_config()
        x = cfg.get("widget_x")
        y = cfg.get("widget_y")
        if isinstance(x, int) and isinstance(y, int):
            x = max(0, min(screen_w - w, x))
            y = max(0, min(screen_h - h - 40, y))
        else:
            x = max(0, screen_w - w - 24)
            y = max(0, screen_h - h - 78)

        self.root.geometry(f"+{x}+{y}")

    def _dock_to_antigravity_rect(self, ag_hwnd: int) -> None:
        rect = get_window_rect(ag_hwnd)
        if rect is None or rect == self._last_dock_rect:
            return
        self._last_dock_rect = rect
        left, top, right, bottom = rect
        self.root.update_idletasks()
        w = max(self.root.winfo_reqwidth(), self.root.winfo_width())
        h = max(self.root.winfo_reqheight(), self.root.winfo_height())
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()

        x = max(left + 8, min(screen_w - w - 8, right - w - 22))
        y = max(top + 8, min(screen_h - h - 40, bottom - h - 76))
        self.root.geometry(f"+{x}+{y}")

    def _start_drag(self, event: tk.Event[Any]) -> None:
        self._dragging = True
        self._drag_origin_x = event.x_root - self.root.winfo_x()
        self._drag_origin_y = event.y_root - self.root.winfo_y()

    def _do_drag(self, event: tk.Event[Any]) -> None:
        x = event.x_root - self._drag_origin_x
        y = event.y_root - self._drag_origin_y
        self.root.geometry(f"+{x}+{y}")

    def _end_drag(self, _: tk.Event[Any]) -> None:
        self._dragging = False
        self.root.update_idletasks()
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        x = max(0, min(screen_w - w, self.root.winfo_x()))
        y = max(0, min(screen_h - h - 32, self.root.winfo_y()))
        self.root.geometry(f"+{x}+{y}")

        cfg = load_config()
        cfg["widget_x"] = x
        cfg["widget_y"] = y
        save_config(cfg)

    def _restore_ag_focus(self) -> None:
        if self._last_ag_hwnd:
            self.root.after(40, lambda: restore_focus_to_window(self._last_ag_hwnd))

    def _play_latest_standalone(self) -> None:
        cfg = load_config()
        state = load_state()
        transcript_path = str(state.get("last_transcript_path") or "")
        _, messages = list_assistant_messages(transcript_path, limit=1)
        content = ""
        if messages:
            content = str(messages[0].get("content") or "")
        elif transcript_path:
            extracted = extract_last_assistant_reply(transcript_path)
            if extracted:
                content = extracted[1]
        cleaned = clean_for_speech(
            content,
            max_chars=int(cfg["max_chars"]),
            announce_code_blocks=bool(cfg["announce_code_blocks"]),
        )
        if not cleaned:
            return
        engine_name = str(cfg.get("engine") or "piper")
        voice_name = (
            str(cfg.get("edge_voice") or "es-MX-DaliaNeural")
            if engine_name == "edge"
            else str(cfg.get("voice") or "es_MX-claude-high")
        )
        spawn_speaker(cleaned, engine=engine_name, voice=voice_name, speed=float(cfg["speed"]))

    def _on_play_pause(self) -> None:
        live = _read_live_state()
        status = str(live.get("status") or "idle")
        if status == "playing":
            send_mcp_command({"action": "pause"})
        elif status == "paused":
            send_mcp_command({"action": "resume"})
        else:
            if not send_mcp_command({"action": "play_latest"}):
                self._play_latest_standalone()
        self._restore_ag_focus()

    def _on_stop(self) -> None:
        send_mcp_command({"action": "stop"})
        stop_playback()
        self._restore_ag_focus()

    def _on_toggle_auto(self) -> None:
        cfg = load_config()
        new_val = not bool(cfg.get("enabled", True))
        cfg["enabled"] = new_val
        save_config(cfg)
        if not new_val:
            send_mcp_command({"action": "stop"})
            stop_playback()
        self._restore_ag_focus()

    def _on_toggle_engine(self) -> None:
        cfg = load_config()
        current = str(cfg.get("engine") or "piper")
        cfg["engine"] = "edge" if current == "piper" else "piper"
        save_config(cfg)
        self._restore_ag_focus()

    def _on_close(self) -> None:
        self.root.destroy()

    def _update_visibility(self, cfg: dict[str, Any]) -> None:
        only_ag = bool(cfg.get("widget_only_in_antigravity", True))
        fg_hwnd, fg_pid, exe_name, title = get_foreground_window_info()
        fg_is_ag = is_antigravity_window(exe_name, title)
        if fg_is_ag and fg_hwnd:
            self._last_ag_hwnd = fg_hwnd

        fg_is_self = fg_pid == self._my_pid and fg_pid > 0
        ag_still_visible = is_window_visible_and_not_minimized(self._last_ag_hwnd)

        visible_now = should_show_widget(
            only_in_antigravity=only_ag,
            fg_is_antigravity=fg_is_ag,
            fg_is_self=fg_is_self,
            ag_still_visible=ag_still_visible,
            is_dragging=self._dragging,
        )

        if not visible_now:
            if self._visible:
                self.root.withdraw()
                self._visible = False
            return

        if fg_is_ag and cfg.get("widget_x") is None and cfg.get("widget_y") is None:
            self._dock_to_antigravity_rect(fg_hwnd)

        if not self._visible:
            self.root.deiconify()
            self.root.attributes("-topmost", True)
            self._visible = True

    def _poll(self) -> None:
        try:
            cfg = load_config()
            self._update_visibility(cfg)
            if not self._visible:
                self.root.after(200, self._poll)
                return

            live = _read_live_state()
            mcp_alive = is_mcp_server_running()
            standalone_playing = is_pid_running()

            status = str(live.get("status") or "idle")
            if not mcp_alive:
                status = "playing" if standalone_playing else "idle"

            enabled = bool(cfg.get("enabled", True))
            engine_name = str(cfg.get("engine") or "piper")
            chunk_idx = int(live.get("chunk_index") or 0)
            total_chunks = int(live.get("total_chunks") or 0)
            current_text = str(live.get("current_text") or "").strip()

            self._pulse_phase = not self._pulse_phase
            if status == "playing":
                dot_color = "#4ade80" if self._pulse_phase else "#16a34a"
            elif status == "paused":
                dot_color = "#f59e0b"
            elif not enabled:
                dot_color = "#ef4444"
            else:
                dot_color = "#64748b"

            caption = ""
            if status in ("playing", "paused") and current_text:
                prefix = f"({chunk_idx + 1}/{total_chunks}) " if total_chunks > 0 else ""
                full_line = (prefix + current_text).replace("\n", " ")
                caption = full_line[:52] + ("…" if len(full_line) > 52 else "")

            render_key = (status, enabled, engine_name, dot_color, caption)
            if render_key != self._last_render_key:
                self._last_render_key = render_key
                self.dot.configure(fg=dot_color)

                if status == "playing":
                    self.btn_play_pause.configure(
                        text="⏸ Pausar", bg="#16a34a", activebackground="#15803d"
                    )
                elif status == "paused":
                    self.btn_play_pause.configure(
                        text="▶ Seguir", bg="#d97706", activebackground="#b45309"
                    )
                else:
                    self.btn_play_pause.configure(
                        text="▶ Leer", bg="#2563eb", activebackground="#1d4ed8"
                    )

                if enabled:
                    self.btn_auto.configure(text="Auto ON", bg="#1e3a5f", fg="#93c5fd")
                else:
                    self.btn_auto.configure(text="Auto OFF", bg="#2a1f26", fg="#f87171")

                self.btn_engine.configure(text="🌐" if engine_name == "edge" else "⚡")

                if caption:
                    self.caption_label.configure(text=caption)
                    if not self._caption_visible:
                        self.caption_label.pack(fill="x", pady=(4, 0))
                        self._caption_visible = True
                elif self._caption_visible:
                    self.caption_label.pack_forget()
                    self._caption_visible = False
        except Exception as exc:
            append_log(f"floating_widget poll error: {exc!r}")

        self.root.after(200, self._poll)

    def run(self) -> None:
        self.root.mainloop()


def _write_widget_pid(pid: int) -> None:
    WIDGET_PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    WIDGET_PID_FILE.write_text(str(pid), encoding="utf-8")


def _cleanup_widget_pid(my_pid: int) -> None:
    try:
        if WIDGET_PID_FILE.is_file() and WIDGET_PID_FILE.read_text(encoding="utf-8").strip() == str(my_pid):
            WIDGET_PID_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def main() -> int:
    if is_widget_running():
        return 0

    _enable_dpi_awareness()
    my_pid = os.getpid()
    _write_widget_pid(my_pid)
    atexit.register(_cleanup_widget_pid, my_pid)
    try:
        app = GravyVozFloatingWidget()
        app.run()
        return 0
    except Exception as exc:
        append_log(f"floating_widget fatal error: {exc!r}")
        return 1
    finally:
        _cleanup_widget_pid(my_pid)


if __name__ == "__main__":
    raise SystemExit(main())
