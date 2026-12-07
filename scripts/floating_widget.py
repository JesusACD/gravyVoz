from __future__ import annotations

import atexit
import ctypes
from ctypes import wintypes
import json
import os
import sys
import threading
import tkinter as tk
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from cleaner import clean_for_speech_segments
from config import load_config, load_state, save_config, save_state
from paths import LIVE_STATE_FILE, WIDGET_PID_FILE, append_log
from process_ctl import (
    is_mcp_server_running,
    is_pid_running,
    is_widget_running,
    send_mcp_command,
    spawn_speaker,
    stop_playback,
)
from transcript import (
    extract_last_assistant_reply,
    list_assistant_messages,
    list_recent_conversations,
    resolve_active_transcript_path,
)

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWA_BORDER_COLOR = 34
_DWMWCP_ROUND = 2
_SWP_NOSIZE = 0x0001
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010

_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_NOREPEAT = 0x4000
_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012
_HOTKEY_SPECS: tuple[tuple[int, int, int, str], ...] = (
    (1, _MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT, 0x20, "play_pause"),  # Ctrl+Alt+Space
    (2, _MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT, 0x53, "stop"),        # Ctrl+Alt+S
    (3, _MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT, 0x25, "prev"),        # Ctrl+Alt+Left
    (4, _MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT, 0x27, "next"),        # Ctrl+Alt+Right
    (5, _MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT, 0x26, "vol_up"),      # Ctrl+Alt+Up
    (6, _MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT, 0x28, "vol_down"),    # Ctrl+Alt+Down
)

# Antigravity obsidian-carbon design tokens
_THEME = {
    "bg": "#17181B",
    "border_hex": "#2C2E35",
    "border_colorref": 0x00352E2C,  # COLORREF 0x00BBGGRR for #2C2E35
    "divider": "#25272E",
    "chip_bg": "#22242A",
    "chip_hover": "#2C2F37",
    "ghost_hover": "#22242A",
    "text_primary": "#ECEEF2",
    "text_secondary": "#9A9EA8",
    "text_muted": "#636772",
    "primary_bg": "#F1F3F5",
    "primary_hover": "#FFFFFF",
    "primary_fg": "#111215",
    "accent_blue": "#5E9BFF",
    "accent_blue_soft": "#8AB4FF",
    "accent_blue_bg": "#1E2533",
    "accent_blue_hover": "#263044",
    "paused_bg": "#26231D",
    "paused_hover": "#312C22",
    "paused_fg": "#FBBF24",
    "danger_fg": "#F87171",
    "danger_hover_bg": "#2A1F23",
    "word_done": "#5A5E68",
    "word_active_fg": "#F3F4F6",
    "word_active_bg": "#242B3A",
    "word_next": "#A8ACB6",
    "progress_track": "#24262D",
}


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


def is_hotkey_allowed(
    *,
    hotkeys_enabled: bool,
    only_in_antigravity: bool,
    fg_is_antigravity: bool,
    fg_is_self: bool,
) -> bool:
    if not hotkeys_enabled:
        return False
    if not only_in_antigravity:
        return True
    return fg_is_antigravity or fg_is_self


def clamp_inside_rect(
    x: int,
    y: int,
    w: int,
    h: int,
    rect: tuple[int, int, int, int],
    *,
    pad_x: int = 10,
    pad_top: int = 36,
    pad_bottom: int = 10,
) -> tuple[int, int]:
    left, top, right, bottom = rect
    min_x = left + pad_x
    max_x = max(min_x, right - w - pad_x)
    min_y = top + pad_top
    max_y = max(min_y, bottom - h - pad_bottom)
    clamped_x = max(min_x, min(max_x, int(x)))
    clamped_y = max(min_y, min(max_y, int(y)))
    return clamped_x, clamped_y


def compute_docked_position(
    rect: tuple[int, int, int, int],
    w: int,
    h: int,
    offset_right: int,
    offset_bottom: int,
) -> tuple[int, int]:
    _, _, right, bottom = rect
    raw_x = right - w - max(0, int(offset_right))
    raw_y = bottom - h - max(0, int(offset_bottom))
    return clamp_inside_rect(raw_x, raw_y, w, h, rect)


def build_karaoke_window(
    text: str,
    active_word_idx: int,
    max_words: int = 12,
) -> tuple[list[str], int, bool, bool]:
    words = text.split()
    if not words:
        return ([], -1, False, False)
    clamped = max(0, min(len(words) - 1, int(active_word_idx))) if active_word_idx >= 0 else 0
    if len(words) <= max_words:
        return (words, clamped if active_word_idx >= 0 else -1, False, False)

    behind = min(4, max_words // 3)
    start = max(0, min(len(words) - max_words, clamped - behind))
    end = min(len(words), start + max_words)
    rel_idx = (clamped - start) if active_word_idx >= 0 else -1
    return (words[start:end], rel_idx, start > 0, end < len(words))


def _enable_dpi_awareness() -> None:
    try:
        u32 = ctypes.windll.user32
        if hasattr(u32, "SetProcessDpiAwarenessContext"):
            if u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def _apply_dwm_rounded_style(hwnd: int) -> bool:
    if not hwnd:
        return False
    try:
        dwm = ctypes.windll.dwmapi
        pref = wintypes.DWORD(_DWMWCP_ROUND)
        hr1 = dwm.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(_DWMWA_WINDOW_CORNER_PREFERENCE),
            ctypes.byref(pref),
            ctypes.sizeof(pref),
        )
        border = wintypes.DWORD(_THEME["border_colorref"])
        dwm.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(_DWMWA_BORDER_COLOR),
            ctypes.byref(border),
            ctypes.sizeof(border),
        )
        return hr1 == 0
    except Exception:
        return False


def get_virtual_screen_rect() -> tuple[int, int, int, int]:
    try:
        u32 = ctypes.windll.user32
        vx = int(u32.GetSystemMetrics(76))
        vy = int(u32.GetSystemMetrics(77))
        vw = int(u32.GetSystemMetrics(78))
        vh = int(u32.GetSystemMetrics(79))
        if vw > 0 and vh > 0:
            return (vx, vy, vx + vw, vy + vh)
    except Exception:
        pass
    return (0, 0, 1920, 1080)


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
        dwm = ctypes.windll.dwmapi
        hr = dwm.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(_DWMWA_EXTENDED_FRAME_BOUNDS),
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        if hr == 0 and rect.right > rect.left and rect.bottom > rect.top:
            return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception:
        pass
    try:
        rect = wintypes.RECT()
        if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            if rect.right > rect.left and rect.bottom > rect.top:
                return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception:
        pass
    return None


def get_window_title(hwnd: int) -> str:
    if not hwnd:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, 512)
        return buf.value or ""
    except Exception:
        return ""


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
        "current_section": "",
        "engine": "piper",
        "voice": "",
        "lang": "es",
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
    """Antigravity-styled frameless floating control pill for GravyVoz."""

    def __init__(self) -> None:
        bg = _THEME["bg"]
        self.root = tk.Tk()
        self.root.title("GravyVoz Control")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.96)
        self.root.configure(bg=bg)

        self._my_pid = os.getpid()
        self._drag_origin_x = 0
        self._drag_origin_y = 0
        self._dragging = False
        self._visible = False
        self._dwm_applied = False
        self._last_ag_hwnd = 0
        self._last_dock_state: tuple[Any, ...] | None = None
        self._pulse_phase = False
        self._pulse_ticks = 0
        self._caption_visible = False
        self._volume_visible = False
        self._conv_visible = False
        self._collapsed = False
        self._syncing_volume_scale = False
        self._last_render_key: tuple[Any, ...] | None = None
        self._hover_colors: dict[tk.Widget, tuple[str, str, str, str]] = {}
        self._hotkey_thread: threading.Thread | None = None
        self._hotkey_tid: int = 0
        self._hotkeys_active = False

        self.outer = tk.Frame(self.root, bg=bg, padx=10, pady=7)
        self.outer.pack(fill="both", expand=True)

        self.row = tk.Frame(self.outer, bg=bg)
        self.row.pack(fill="x")

        self.grip = tk.Label(
            self.row,
            text="⋮⋮",
            fg=_THEME["text_muted"],
            bg=bg,
            font=("Segoe UI", 9, "bold"),
            cursor="fleur",
            padx=2,
        )
        self.grip.pack(side="left")

        self.dot = tk.Label(
            self.row,
            text="●",
            fg=_THEME["text_muted"],
            bg=bg,
            font=("Segoe UI", 8),
            cursor="fleur",
            padx=4,
        )
        self.dot.pack(side="left")

        self.btn_play_pause = self._make_pill_button(
            self.row,
            text="▶  Leer",
            command=self._on_play_pause,
            bg=_THEME["primary_bg"],
            hover_bg=_THEME["primary_hover"],
            fg=_THEME["primary_fg"],
            hover_fg=_THEME["primary_fg"],
            padx=11,
            pady=4,
            font=("Segoe UI", 8, "bold"),
        )
        self.btn_play_pause.pack(side="left", padx=(2, 6))

        self.btn_stop = self._make_pill_button(
            self.row,
            text="■",
            command=self._on_stop,
            bg=bg,
            hover_bg=_THEME["danger_hover_bg"],
            fg=_THEME["text_secondary"],
            hover_fg=_THEME["danger_fg"],
            padx=7,
            pady=4,
            font=("Segoe UI", 8),
        )
        self.btn_stop.pack(side="left", padx=(0, 4))

        self.extra_row = tk.Frame(self.row, bg=bg)
        self.extra_row.pack(side="left")

        tk.Frame(self.extra_row, bg=_THEME["divider"], width=1, height=16).pack(
            side="left", padx=(2, 6), pady=3
        )

        self.btn_auto = self._make_pill_button(
            self.extra_row,
            text="• Auto",
            command=self._on_toggle_auto,
            bg=_THEME["accent_blue_bg"],
            hover_bg=_THEME["accent_blue_hover"],
            fg=_THEME["accent_blue_soft"],
            hover_fg=_THEME["text_primary"],
            padx=8,
            pady=4,
            font=("Segoe UI", 8, "bold"),
        )
        self.btn_auto.pack(side="left", padx=(0, 4))

        self.btn_brief = self._make_pill_button(
            self.extra_row,
            text="Breve",
            command=self._on_toggle_brief,
            bg=bg,
            hover_bg=_THEME["ghost_hover"],
            fg=_THEME["text_muted"],
            hover_fg=_THEME["text_secondary"],
            padx=7,
            pady=4,
            font=("Segoe UI", 8, "bold"),
        )
        self.btn_brief.pack(side="left", padx=(0, 4))

        self.btn_engine = self._make_pill_button(
            self.extra_row,
            text="Edge",
            command=self._on_toggle_engine,
            bg=_THEME["chip_bg"],
            hover_bg=_THEME["chip_hover"],
            fg=_THEME["text_secondary"],
            hover_fg=_THEME["text_primary"],
            padx=8,
            pady=4,
            font=("Segoe UI", 8, "bold"),
        )
        self.btn_engine.pack(side="left", padx=(0, 4))

        self.btn_chats = self._make_pill_button(
            self.extra_row,
            text="Chat ▾",
            command=self._on_toggle_conv_picker,
            bg=bg,
            hover_bg=_THEME["ghost_hover"],
            fg=_THEME["text_secondary"],
            hover_fg=_THEME["text_primary"],
            padx=7,
            pady=4,
            font=("Segoe UI", 8),
        )
        self.btn_chats.pack(side="left", padx=(0, 2))

        self.btn_volume = self._make_pill_button(
            self.extra_row,
            text="100%",
            command=self._on_toggle_volume_bar,
            bg=bg,
            hover_bg=_THEME["ghost_hover"],
            fg=_THEME["text_secondary"],
            hover_fg=_THEME["text_primary"],
            padx=7,
            pady=4,
            font=("Segoe UI", 8),
        )
        self.btn_volume.pack(side="left", padx=(0, 2))
        self.btn_volume.bind("<MouseWheel>", self._on_volume_wheel)

        self.btn_collapse = self._make_pill_button(
            self.row,
            text="◂",
            command=self._on_toggle_collapse,
            bg=bg,
            hover_bg=_THEME["ghost_hover"],
            fg=_THEME["text_muted"],
            hover_fg=_THEME["text_primary"],
            padx=5,
            pady=4,
            font=("Segoe UI", 8, "bold"),
        )
        self.btn_collapse.pack(side="left", padx=(0, 1))

        self.btn_close = self._make_pill_button(
            self.row,
            text="✕",
            command=self._on_close,
            bg=bg,
            hover_bg=_THEME["ghost_hover"],
            fg=_THEME["text_muted"],
            hover_fg=_THEME["text_primary"],
            padx=6,
            pady=4,
            font=("Segoe UI", 8),
        )
        self.btn_close.pack(side="left")

        # Collapsible volume bar (Antigravity monochrome style)
        self.volume_frame = tk.Frame(self.outer, bg=bg)
        tk.Frame(self.volume_frame, bg=_THEME["divider"], height=1).pack(
            fill="x", pady=(4, 6)
        )
        vol_row = tk.Frame(self.volume_frame, bg=bg)
        vol_row.pack(fill="x")

        vol_title = tk.Label(
            vol_row,
            text="Volumen",
            fg=_THEME["text_muted"],
            bg=bg,
            font=("Segoe UI", 8),
            padx=2,
        )
        vol_title.pack(side="left", padx=(0, 6))

        self.btn_vol_down = self._make_pill_button(
            vol_row,
            text="−",
            command=lambda: self._step_volume(-0.1),
            bg=_THEME["chip_bg"],
            hover_bg=_THEME["chip_hover"],
            fg=_THEME["text_secondary"],
            hover_fg=_THEME["text_primary"],
            padx=6,
            pady=1,
            font=("Segoe UI", 8, "bold"),
        )
        self.btn_vol_down.pack(side="left")

        self.volume_scale = tk.Scale(
            vol_row,
            from_=0,
            to=150,
            resolution=5,
            orient="horizontal",
            showvalue=False,
            length=135,
            sliderlength=11,
            width=6,
            bg=bg,
            fg=_THEME["text_primary"],
            troughcolor=_THEME["chip_bg"],
            activebackground=_THEME["accent_blue"],
            highlightthickness=0,
            bd=0,
            command=self._on_volume_scale_changed,
        )
        self.volume_scale.pack(side="left", fill="x", expand=True, padx=6)
        self.volume_scale.bind("<MouseWheel>", self._on_volume_wheel)

        self.btn_vol_up = self._make_pill_button(
            vol_row,
            text="+",
            command=lambda: self._step_volume(0.1),
            bg=_THEME["chip_bg"],
            hover_bg=_THEME["chip_hover"],
            fg=_THEME["text_secondary"],
            hover_fg=_THEME["text_primary"],
            padx=6,
            pady=1,
            font=("Segoe UI", 8, "bold"),
        )
        self.btn_vol_up.pack(side="left")

        self.volume_pct_label = tk.Label(
            vol_row,
            text="100%",
            fg=_THEME["text_secondary"],
            bg=bg,
            font=("Segoe UI", 8, "bold"),
            width=5,
            anchor="e",
        )
        self.volume_pct_label.pack(side="left", padx=(4, 0))

        # Collapsible conversation / tab picker
        self.conv_frame = tk.Frame(self.outer, bg=bg)
        tk.Frame(self.conv_frame, bg=_THEME["divider"], height=1).pack(
            fill="x", pady=(4, 5)
        )
        self.conv_list_frame = tk.Frame(self.conv_frame, bg=bg)
        self.conv_list_frame.pack(fill="x")

        # Collapsible karaoke reading guide (Antigravity monochrome + blue accent)
        self.guide_frame = tk.Frame(self.outer, bg=bg)
        tk.Frame(self.guide_frame, bg=_THEME["divider"], height=1).pack(
            fill="x", pady=(5, 5)
        )
        self.section_label = tk.Label(
            self.guide_frame,
            text="",
            fg=_THEME["accent_blue_soft"],
            bg=bg,
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            justify="left",
            padx=2,
        )
        self.section_label.pack(fill="x", pady=(0, 2))

        self.guide_text = tk.Text(
            self.guide_frame,
            height=2,
            width=44,
            wrap="word",
            relief="flat",
            bd=0,
            highlightthickness=0,
            bg=bg,
            fg=_THEME["word_next"],
            padx=2,
            pady=1,
            font=("Segoe UI", 8),
            cursor="arrow",
            state="disabled",
            takefocus=0,
        )
        self.guide_text.tag_configure("ellipsis", foreground=_THEME["text_muted"])
        self.guide_text.tag_configure("done", foreground=_THEME["word_done"])
        self.guide_text.tag_configure(
            "active",
            foreground=_THEME["word_active_fg"],
            background=_THEME["word_active_bg"],
            font=("Segoe UI", 8, "bold"),
        )
        self.guide_text.tag_configure("next", foreground=_THEME["word_next"])
        self.guide_text.pack(fill="x")

        self.progress_canvas = tk.Canvas(
            self.guide_frame,
            height=2,
            bg=_THEME["progress_track"],
            highlightthickness=0,
            bd=0,
        )
        self.progress_canvas.pack(fill="x", pady=(4, 0))

        for drag_widget in (self.grip, self.dot):
            drag_widget.bind("<ButtonPress-1>", self._start_drag)
            drag_widget.bind("<B1-Motion>", self._do_drag)
            drag_widget.bind("<ButtonRelease-1>", self._end_drag)

        self._apply_initial_position()
        self.root.withdraw()
        self._poll()

    def _make_pill_button(
        self,
        parent: tk.Widget,
        *,
        text: str,
        command: Any,
        bg: str,
        hover_bg: str,
        fg: str,
        hover_fg: str,
        padx: int,
        pady: int,
        font: tuple[Any, ...],
    ) -> tk.Button:
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=hover_bg,
            activeforeground=hover_fg,
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=padx,
            pady=pady,
            font=font,
            cursor="hand2",
            takefocus=0,
        )
        self._set_button_style(btn, bg=bg, hover_bg=hover_bg, fg=fg, hover_fg=hover_fg)
        btn.bind("<Enter>", lambda _, b=btn: self._on_btn_hover(b, True))
        btn.bind("<Leave>", lambda _, b=btn: self._on_btn_hover(b, False))
        return btn

    def _set_button_style(
        self,
        btn: tk.Button,
        *,
        bg: str,
        hover_bg: str,
        fg: str,
        hover_fg: str,
        text: str | None = None,
    ) -> None:
        self._hover_colors[btn] = (bg, hover_bg, fg, hover_fg)
        kwargs: dict[str, Any] = {
            "bg": bg,
            "fg": fg,
            "activebackground": hover_bg,
            "activeforeground": hover_fg,
        }
        if text is not None:
            kwargs["text"] = text
        btn.configure(**kwargs)

    def _on_btn_hover(self, btn: tk.Button, entered: bool) -> None:
        colors = self._hover_colors.get(btn)
        if not colors:
            return
        bg, hover_bg, fg, hover_fg = colors
        btn.configure(bg=hover_bg if entered else bg, fg=hover_fg if entered else fg)

    def _ensure_dwm_chrome(self) -> None:
        if self._dwm_applied:
            return
        try:
            self.root.update_idletasks()
            u32 = ctypes.windll.user32
            hwnd = self.root.winfo_id()
            top_hwnd = u32.GetParent(hwnd) or hwnd
            if _apply_dwm_rounded_style(top_hwnd):
                self._dwm_applied = True
        except Exception:
            pass

    def _widget_size(self) -> tuple[int, int]:
        self.root.update_idletasks()
        w = max(self.root.winfo_reqwidth(), self.root.winfo_width())
        h = max(self.root.winfo_reqheight(), self.root.winfo_height())
        return w, h

    def _move_window(self, x: int, y: int) -> None:
        self.root.geometry(f"+{int(x)}+{int(y)}")
        try:
            u32 = ctypes.windll.user32
            hwnd = self.root.winfo_id()
            top_hwnd = u32.GetParent(hwnd) or hwnd
            u32.SetWindowPos(
                top_hwnd,
                0,
                int(x),
                int(y),
                0,
                0,
                _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE,
            )
        except Exception:
            pass

    def _apply_initial_position(self) -> None:
        w, h = self._widget_size()
        vrect = get_virtual_screen_rect()
        cfg = load_config()
        x = cfg.get("widget_x")
        y = cfg.get("widget_y")
        if isinstance(x, int) and isinstance(y, int):
            cx, cy = clamp_inside_rect(x, y, w, h, vrect, pad_x=8, pad_top=8, pad_bottom=40)
        else:
            cx, cy = compute_docked_position(
                vrect,
                w,
                h,
                int(cfg.get("widget_offset_right", 24)),
                int(cfg.get("widget_offset_bottom", 76)),
            )
        self._move_window(cx, cy)

    def _dock_inside_antigravity(self, ag_hwnd: int, cfg: dict[str, Any]) -> None:
        ag_rect = get_window_rect(ag_hwnd)
        if ag_rect is None:
            return
        w, h = self._widget_size()
        off_r = int(cfg.get("widget_offset_right", 24))
        off_b = int(cfg.get("widget_offset_bottom", 76))
        x, y = compute_docked_position(ag_rect, w, h, off_r, off_b)
        state_key = (ag_rect, w, h, x, y)
        if state_key != self._last_dock_state:
            self._last_dock_state = state_key
            self._move_window(x, y)

    def _start_drag(self, event: tk.Event[Any]) -> None:
        self._dragging = True
        self._drag_origin_x = event.x_root - self.root.winfo_x()
        self._drag_origin_y = event.y_root - self.root.winfo_y()

    def _do_drag(self, event: tk.Event[Any]) -> None:
        raw_x = event.x_root - self._drag_origin_x
        raw_y = event.y_root - self._drag_origin_y
        w, h = self._widget_size()
        cfg = load_config()
        if bool(cfg.get("widget_only_in_antigravity", True)) and self._last_ag_hwnd:
            ag_rect = get_window_rect(self._last_ag_hwnd)
            if ag_rect is not None:
                raw_x, raw_y = clamp_inside_rect(raw_x, raw_y, w, h, ag_rect)
        else:
            vrect = get_virtual_screen_rect()
            raw_x, raw_y = clamp_inside_rect(
                raw_x, raw_y, w, h, vrect, pad_x=0, pad_top=0, pad_bottom=32
            )
        self._move_window(raw_x, raw_y)

    def _end_drag(self, _: tk.Event[Any]) -> None:
        self._dragging = False
        w, h = self._widget_size()
        cur_x = self.root.winfo_x()
        cur_y = self.root.winfo_y()
        cfg = load_config()

        if bool(cfg.get("widget_only_in_antigravity", True)) and self._last_ag_hwnd:
            ag_rect = get_window_rect(self._last_ag_hwnd)
            if ag_rect is not None:
                x, y = clamp_inside_rect(cur_x, cur_y, w, h, ag_rect)
                self._move_window(x, y)
                _, _, right, bottom = ag_rect
                cfg["widget_offset_right"] = max(10, right - (x + w))
                cfg["widget_offset_bottom"] = max(10, bottom - (y + h))
                self._last_dock_state = (ag_rect, w, h, x, y)
                save_config(cfg)
                return

        vrect = get_virtual_screen_rect()
        x, y = clamp_inside_rect(cur_x, cur_y, w, h, vrect, pad_x=0, pad_top=0, pad_bottom=32)
        self._move_window(x, y)
        cfg["widget_x"] = x
        cfg["widget_y"] = y
        save_config(cfg)

    def _restore_ag_focus(self) -> None:
        if self._last_ag_hwnd:
            self.root.after(40, lambda: restore_focus_to_window(self._last_ag_hwnd))

    def _active_ag_title(self) -> str:
        fg_hwnd, _, exe_name, title = get_foreground_window_info()
        if fg_hwnd and is_antigravity_window(exe_name, title):
            self._last_ag_hwnd = fg_hwnd
            return title
        return get_window_title(self._last_ag_hwnd)

    def _play_latest_standalone(self, window_title: str = "") -> None:
        cfg = load_config()
        state = load_state()
        transcript_path = resolve_active_transcript_path("", state, window_title=window_title)
        _, messages = list_assistant_messages(transcript_path, limit=1)
        content = ""
        if messages:
            content = str(messages[0].get("content") or "")
        elif transcript_path:
            extracted = extract_last_assistant_reply(transcript_path)
            if extracted:
                content = extracted[1]
        segments = clean_for_speech_segments(
            content,
            max_chars=int(cfg["max_chars"]),
            announce_code_blocks=bool(cfg["announce_code_blocks"]),
            brief=bool(cfg.get("brief_mode", False)),
            brief_threshold_chars=int(cfg.get("brief_threshold_chars", 600)),
        )
        cleaned = "\n".join(seg["text"] for seg in segments if seg.get("text"))
        if not cleaned:
            return
        engine_name = str(cfg.get("engine") or "piper")
        voice_name = (
            str(cfg.get("edge_voice") or "es-MX-DaliaNeural")
            if engine_name == "edge"
            else str(cfg.get("voice") or "es_MX-claude-high")
        )
        spawn_speaker(
            cleaned,
            engine=engine_name,
            voice=voice_name,
            speed=float(cfg["speed"]),
            volume=float(cfg.get("volume", 1.0)),
        )

    def _on_play_pause(self) -> None:
        live = _read_live_state()
        status = str(live.get("status") or "idle")
        if status == "playing":
            send_mcp_command({"action": "pause"})
        elif status == "paused":
            send_mcp_command({"action": "resume"})
        else:
            ag_title = self._active_ag_title()
            if not send_mcp_command({"action": "play_latest", "window_title": ag_title}):
                self._play_latest_standalone(window_title=ag_title)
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

    def _on_toggle_brief(self) -> None:
        cfg = load_config()
        cfg["brief_mode"] = not bool(cfg.get("brief_mode", False))
        save_config(cfg)
        self._restore_ag_focus()

    def _apply_collapsed_layout(self, collapsed: bool) -> bool:
        if collapsed == self._collapsed:
            return False
        self._collapsed = collapsed
        if collapsed:
            self.extra_row.pack_forget()
            if self._volume_visible:
                self.volume_frame.pack_forget()
                self._volume_visible = False
            if self._conv_visible:
                self.conv_frame.pack_forget()
                self._conv_visible = False
            if self._caption_visible:
                self.guide_frame.pack_forget()
                self._caption_visible = False
            self.btn_collapse.configure(text="▸")
        else:
            self.extra_row.pack(side="left", before=self.btn_collapse)
            self.btn_collapse.configure(text="◂")
        return True

    def _on_toggle_collapse(self) -> None:
        cfg = load_config()
        new_val = not bool(cfg.get("widget_collapsed", False))
        cfg["widget_collapsed"] = new_val
        save_config(cfg)
        if self._apply_collapsed_layout(new_val):
            if bool(cfg.get("widget_only_in_antigravity", True)) and self._last_ag_hwnd:
                self._dock_inside_antigravity(self._last_ag_hwnd, cfg)
        self._restore_ag_focus()

    def _populate_conv_picker(self) -> None:
        for child in self.conv_list_frame.winfo_children():
            child.destroy()

        state = load_state()
        focused_id = str(state.get("focused_conversation_id") or "")
        focused_tp = str(state.get("focused_transcript_path") or "")
        convs = list_recent_conversations(limit=7)
        if not convs:
            tk.Label(
                self.conv_list_frame,
                text="Sin conversaciones recientes",
                fg=_THEME["text_muted"],
                bg=_THEME["bg"],
                font=("Segoe UI", 8),
                anchor="w",
                padx=4,
                pady=3,
            ).pack(fill="x")
            return

        for item in convs:
            cid = str(item.get("conversation_id") or "")
            tp = str(item.get("transcript_path") or "")
            raw_title = str(item.get("title") or cid[:8])
            project = str(item.get("project") or "")
            age = str(item.get("age") or "")
            short_title = raw_title[:42].rstrip() + "…" if len(raw_title) > 42 else raw_title
            meta_bits = [bit for bit in (age, project) if bit]
            meta_part = f"[{' · '.join(meta_bits)}] " if meta_bits else ""
            is_selected = (cid and cid == focused_id) or (tp and tp == focused_tp)
            prefix = "●  " if is_selected else "○  "
            btn = self._make_pill_button(
                self.conv_list_frame,
                text=f"{prefix}{meta_part}{short_title}",
                command=lambda c=cid, p=tp: self._on_select_conversation(c, p),
                bg=_THEME["accent_blue_bg"] if is_selected else _THEME["bg"],
                hover_bg=_THEME["accent_blue_hover"] if is_selected else _THEME["chip_hover"],
                fg=_THEME["accent_blue_soft"] if is_selected else _THEME["text_secondary"],
                hover_fg=_THEME["text_primary"],
                padx=6,
                pady=3,
                font=("Segoe UI", 8, "bold" if is_selected else "normal"),
            )
            btn.configure(anchor="w")
            btn.pack(fill="x", pady=1)

    def _on_toggle_conv_picker(self) -> None:
        cfg = load_config()
        if self._conv_visible:
            self.conv_frame.pack_forget()
            self._conv_visible = False
        else:
            self._populate_conv_picker()
            if self._volume_visible:
                self.conv_frame.pack(fill="x", after=self.volume_frame)
            elif self._caption_visible:
                self.conv_frame.pack(fill="x", before=self.guide_frame)
            else:
                self.conv_frame.pack(fill="x")
            self._conv_visible = True
        if bool(cfg.get("widget_only_in_antigravity", True)) and self._last_ag_hwnd:
            self._dock_inside_antigravity(self._last_ag_hwnd, cfg)

    def _on_select_conversation(self, conversation_id: str, transcript_path: str) -> None:
        state = load_state()
        if conversation_id:
            state["focused_conversation_id"] = conversation_id
        if transcript_path:
            state["focused_transcript_path"] = transcript_path
        save_state(state)

        if self._conv_visible:
            self.conv_frame.pack_forget()
            self._conv_visible = False
            cfg = load_config()
            if bool(cfg.get("widget_only_in_antigravity", True)) and self._last_ag_hwnd:
                self._dock_inside_antigravity(self._last_ag_hwnd, cfg)

        if not send_mcp_command(
            {
                "action": "play_latest",
                "transcript_path": transcript_path,
            }
        ):
            self._play_latest_standalone()
        self._restore_ag_focus()

    def _sync_hotkey_listener(self, should_enable: bool) -> None:
        if should_enable and not self._hotkeys_active:
            self._start_hotkey_listener()
        elif not should_enable and self._hotkeys_active:
            self._stop_hotkey_listener()

    def _start_hotkey_listener(self) -> None:
        if self._hotkey_thread and self._hotkey_thread.is_alive():
            self._hotkeys_active = True
            return
        self._hotkeys_active = True
        self._hotkey_tid = 0
        self._hotkey_thread = threading.Thread(
            target=self._hotkey_loop,
            name="GravyVozHotkeys",
            daemon=True,
        )
        self._hotkey_thread.start()

    def _stop_hotkey_listener(self) -> None:
        self._hotkeys_active = False
        tid = self._hotkey_tid
        if tid:
            try:
                ctypes.windll.user32.PostThreadMessageW(tid, _WM_QUIT, 0, 0)
            except Exception:
                pass
        thread = self._hotkey_thread
        if thread and thread.is_alive():
            thread.join(timeout=0.5)
        self._hotkey_thread = None
        self._hotkey_tid = 0

    def _hotkey_loop(self) -> None:
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        self._hotkey_tid = int(k32.GetCurrentThreadId())
        registered: dict[int, str] = {}
        try:
            for hk_id, mods, vk, action in _HOTKEY_SPECS:
                if u32.RegisterHotKey(None, hk_id, mods, vk):
                    registered[hk_id] = action
            if not registered:
                return
            msg = wintypes.MSG()
            while self._hotkeys_active:
                res = u32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if res <= 0:
                    break
                if msg.message == _WM_HOTKEY:
                    action = registered.get(int(msg.wParam))
                    if action:
                        try:
                            self.root.after(0, self._dispatch_hotkey, action)
                        except tk.TclError:
                            break
        except Exception as exc:
            append_log(f"floating_widget hotkey loop error: {exc!r}")
        finally:
            for hk_id in registered:
                try:
                    u32.UnregisterHotKey(None, hk_id)
                except Exception:
                    pass
            self._hotkey_tid = 0

    def _dispatch_hotkey(self, action: str) -> None:
        try:
            cfg = load_config()
            _, fg_pid, exe_name, title = get_foreground_window_info()
            allowed = is_hotkey_allowed(
                hotkeys_enabled=bool(cfg.get("hotkeys_enabled", True)),
                only_in_antigravity=bool(cfg.get("widget_only_in_antigravity", True)),
                fg_is_antigravity=is_antigravity_window(exe_name, title),
                fg_is_self=(fg_pid == self._my_pid and fg_pid > 0),
            )
            if not allowed:
                return
            if action == "play_pause":
                self._on_play_pause()
            elif action == "stop":
                self._on_stop()
            elif action == "prev":
                send_mcp_command({"action": "prev"})
            elif action == "next":
                send_mcp_command({"action": "next"})
            elif action == "vol_up":
                self._step_volume(0.1)
            elif action == "vol_down":
                self._step_volume(-0.1)
        except Exception as exc:
            append_log(f"floating_widget hotkey dispatch error: {exc!r}")

    @staticmethod
    def _volume_label(vol: float) -> str:
        pct = int(round(vol * 100))
        if pct <= 0:
            return "Mute"
        return f"Vol {pct}%"

    def _apply_volume(self, new_vol: float) -> None:
        clamped = round(max(0.0, min(1.5, float(new_vol))), 2)
        cfg = load_config()
        cfg["volume"] = clamped
        save_config(cfg)
        send_mcp_command({"action": "set_volume", "volume": clamped})
        pct = int(round(clamped * 100))
        self.volume_pct_label.configure(text=f"{pct}%")
        self.btn_volume.configure(text=self._volume_label(clamped))

    def _on_toggle_volume_bar(self) -> None:
        cfg = load_config()
        if self._volume_visible:
            self.volume_frame.pack_forget()
            self._volume_visible = False
        else:
            vol = float(cfg.get("volume", 1.0))
            self._syncing_volume_scale = True
            try:
                self.volume_scale.set(int(round(vol * 100)))
            finally:
                self._syncing_volume_scale = False
            self.volume_pct_label.configure(text=f"{int(round(vol * 100))}%")
            if self._caption_visible:
                self.volume_frame.pack(fill="x", before=self.guide_frame)
            else:
                self.volume_frame.pack(fill="x")
            self._volume_visible = True
        if bool(cfg.get("widget_only_in_antigravity", True)) and self._last_ag_hwnd:
            self._dock_inside_antigravity(self._last_ag_hwnd, cfg)

    def _on_volume_scale_changed(self, value: str) -> None:
        if self._syncing_volume_scale:
            return
        try:
            pct = float(value)
        except ValueError:
            return
        self._apply_volume(pct / 100.0)

    def _step_volume(self, delta: float) -> None:
        cfg = load_config()
        new_vol = max(0.0, min(1.5, float(cfg.get("volume", 1.0)) + delta))
        self._syncing_volume_scale = True
        try:
            self.volume_scale.set(int(round(new_vol * 100)))
        finally:
            self._syncing_volume_scale = False
        self._apply_volume(new_vol)

    def _on_volume_wheel(self, event: tk.Event[Any]) -> None:
        delta = 0.1 if getattr(event, "delta", 0) > 0 else -0.1
        self._step_volume(delta)

    def _on_close(self) -> None:
        self._stop_hotkey_listener()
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

        if only_ag and not self._dragging:
            target_hwnd = fg_hwnd if fg_is_ag else self._last_ag_hwnd
            if target_hwnd:
                self._dock_inside_antigravity(target_hwnd, cfg)

        if not self._visible:
            self.root.deiconify()
            self.root.attributes("-topmost", True)
            self._ensure_dwm_chrome()
            self._visible = True

    def _render_karaoke_guide(
        self,
        chunk_idx: int,
        total_chunks: int,
        current_section: str,
        current_text: str,
        active_word: int,
        overall_progress: float,
        lang: str = "es",
    ) -> None:
        lang_tag = " · EN" if lang == "en" else ""
        if current_section:
            header = (
                f"§ {current_section}{lang_tag} · {chunk_idx + 1}/{total_chunks}"
                if total_chunks > 1
                else f"§ {current_section}{lang_tag}"
            )
        elif total_chunks > 0:
            header = f"Lectura{lang_tag} · {chunk_idx + 1}/{total_chunks}"
        else:
            header = "EN" if lang == "en" else ""
        self.section_label.configure(text=header)

        words, rel_idx, has_prefix, has_suffix = build_karaoke_window(
            current_text, active_word, max_words=12
        )
        self.guide_text.configure(state="normal")
        self.guide_text.delete("1.0", "end")
        if has_prefix:
            self.guide_text.insert("end", "… ", "ellipsis")
        for i, word in enumerate(words):
            if i > 0:
                self.guide_text.insert("end", " ", "next")
            if rel_idx < 0:
                tag = "next"
            elif i < rel_idx:
                tag = "done"
            elif i == rel_idx:
                tag = "active"
            else:
                tag = "next"
            self.guide_text.insert("end", word, tag)
        if has_suffix:
            self.guide_text.insert("end", " …", "ellipsis")
        self.guide_text.configure(state="disabled")

        self.progress_canvas.update_idletasks()
        bar_w = max(self.progress_canvas.winfo_width(), 240)
        fill_w = max(0, min(bar_w, int(bar_w * max(0.0, min(1.0, overall_progress)))))
        self.progress_canvas.delete("all")
        if fill_w > 0:
            self.progress_canvas.create_rectangle(
                0, 0, fill_w, 2, fill=_THEME["accent_blue"], outline=""
            )

    def _poll(self) -> None:
        next_delay = 220
        try:
            cfg = load_config()
            self._sync_hotkey_listener(bool(cfg.get("hotkeys_enabled", True)))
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
            if status == "playing":
                next_delay = 120

            enabled = bool(cfg.get("enabled", True))
            brief_mode = bool(cfg.get("brief_mode", False))
            collapsed = bool(cfg.get("widget_collapsed", False))
            engine_name = str(cfg.get("engine") or "piper")
            volume_val = round(float(cfg.get("volume", 1.0)), 2)
            chunk_idx = int(live.get("chunk_index") or 0)
            total_chunks = int(live.get("total_chunks") or 0)
            current_section = str(live.get("current_section") or "").strip()
            current_text = str(live.get("current_text") or "").strip()
            active_word = int(live.get("active_word_index", -1))
            overall_progress = float(live.get("overall_progress") or 0.0)
            active_lang = str(live.get("lang") or "es")

            self._pulse_ticks += 1
            if self._pulse_ticks % 2 == 0:
                self._pulse_phase = not self._pulse_phase

            if status == "playing":
                dot_color = (
                    _THEME["accent_blue_soft"] if self._pulse_phase else _THEME["accent_blue"]
                )
            elif status == "paused":
                dot_color = _THEME["paused_fg"]
            elif not enabled:
                dot_color = _THEME["danger_fg"]
            else:
                dot_color = _THEME["text_muted"]

            show_guide = (
                not collapsed
                and status in ("playing", "paused")
                and bool(current_text)
            )
            guide_key = (
                (
                    chunk_idx,
                    total_chunks,
                    current_section,
                    current_text,
                    active_word,
                    round(overall_progress, 2),
                    active_lang,
                )
                if show_guide
                else None
            )

            render_key = (
                status,
                enabled,
                brief_mode,
                collapsed,
                engine_name,
                volume_val,
                dot_color,
                guide_key,
            )
            if render_key != self._last_render_key:
                self._last_render_key = render_key
                collapse_toggled = self._apply_collapsed_layout(collapsed)
                self.dot.configure(fg=dot_color)

                if status == "playing":
                    self._set_button_style(
                        self.btn_play_pause,
                        text="⏸  Pausar",
                        bg=_THEME["chip_bg"],
                        hover_bg=_THEME["chip_hover"],
                        fg=_THEME["text_primary"],
                        hover_fg=_THEME["text_primary"],
                    )
                elif status == "paused":
                    self._set_button_style(
                        self.btn_play_pause,
                        text="▶  Seguir",
                        bg=_THEME["paused_bg"],
                        hover_bg=_THEME["paused_hover"],
                        fg=_THEME["paused_fg"],
                        hover_fg=_THEME["paused_fg"],
                    )
                else:
                    self._set_button_style(
                        self.btn_play_pause,
                        text="▶  Leer",
                        bg=_THEME["primary_bg"],
                        hover_bg=_THEME["primary_hover"],
                        fg=_THEME["primary_fg"],
                        hover_fg=_THEME["primary_fg"],
                    )

                if enabled:
                    self._set_button_style(
                        self.btn_auto,
                        text="• Auto",
                        bg=_THEME["accent_blue_bg"],
                        hover_bg=_THEME["accent_blue_hover"],
                        fg=_THEME["accent_blue_soft"],
                        hover_fg=_THEME["text_primary"],
                    )
                else:
                    self._set_button_style(
                        self.btn_auto,
                        text="Auto",
                        bg=_THEME["bg"],
                        hover_bg=_THEME["ghost_hover"],
                        fg=_THEME["text_muted"],
                        hover_fg=_THEME["text_secondary"],
                    )

                if brief_mode:
                    self._set_button_style(
                        self.btn_brief,
                        text="• Breve",
                        bg=_THEME["accent_blue_bg"],
                        hover_bg=_THEME["accent_blue_hover"],
                        fg=_THEME["accent_blue_soft"],
                        hover_fg=_THEME["text_primary"],
                    )
                else:
                    self._set_button_style(
                        self.btn_brief,
                        text="Breve",
                        bg=_THEME["bg"],
                        hover_bg=_THEME["ghost_hover"],
                        fg=_THEME["text_muted"],
                        hover_fg=_THEME["text_secondary"],
                    )

                self.btn_engine.configure(text="Edge" if engine_name == "edge" else "Piper")
                self.btn_volume.configure(text=self._volume_label(volume_val))
                vol_pct = int(round(volume_val * 100))
                self.volume_pct_label.configure(text=f"{vol_pct}%")
                if self._volume_visible and int(self.volume_scale.get()) != vol_pct:
                    self._syncing_volume_scale = True
                    try:
                        self.volume_scale.set(vol_pct)
                    finally:
                        self._syncing_volume_scale = False

                caption_toggled = False
                if show_guide:
                    if not self._caption_visible:
                        self.guide_frame.pack(fill="x")
                        self._caption_visible = True
                        caption_toggled = True
                    self._render_karaoke_guide(
                        chunk_idx,
                        total_chunks,
                        current_section,
                        current_text,
                        active_word,
                        overall_progress,
                        active_lang,
                    )
                elif self._caption_visible:
                    self.guide_frame.pack_forget()
                    self._caption_visible = False
                    caption_toggled = True

                if (caption_toggled or collapse_toggled) and bool(cfg.get("widget_only_in_antigravity", True)) and self._last_ag_hwnd:
                    self._dock_inside_antigravity(self._last_ag_hwnd, cfg)
        except Exception as exc:
            append_log(f"floating_widget poll error: {exc!r}")

        self.root.after(next_delay, self._poll)

    def run(self) -> None:
        try:
            self.root.mainloop()
        finally:
            self._stop_hotkey_listener()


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
