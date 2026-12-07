"""Screenshot of the screen the active window is on (or of the active window).

Nothing is cropped or blacked out: the prompts tell the models to use only the street-level
photo and ignore browser tabs, the address bar and the Google Maps controls.
"""
import ctypes
import ctypes.wintypes as wt
from dataclasses import dataclass
from pathlib import Path

import mss
from PIL import Image

from .settings import CaptureSettings

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi
DWMWA_EXTENDED_FRAME_BOUNDS = 9


def set_dpi_aware() -> None:
    """Makes window coordinates and screenshots use real pixels. Call before creating windows."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except OSError:
        user32.SetProcessDPIAware()


@dataclass
class Window:
    hwnd: int
    title: str
    left: int
    top: int
    right: int
    bottom: int
    scale: float


def foreground_window() -> Window | None:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    r = wt.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(r))
    scale = user32.GetDpiForWindow(hwnd) / 96 or 1.0
    return Window(hwnd, buf.value, r.left, r.top, r.right, r.bottom, scale)


def _monitor_of(win: Window, sct) -> dict:
    """The monitor the window centre is on."""
    cx, cy = (win.left + win.right) // 2, (win.top + win.bottom) // 2
    for m in sct.monitors[1:]:
        if m["left"] <= cx < m["left"] + m["width"] and m["top"] <= cy < m["top"] + m["height"]:
            return m
    return sct.monitors[1]


def capture(cfg: CaptureSettings, last_shot: Path | None = None) -> tuple[Image.Image, Window]:
    """Captures the screen (or the active window).

    last_shot: where to save exactly what the AI sees (if cfg.save_last_shot).
    """
    with mss.MSS() as sct:
        win = foreground_window()
        # focus on the desktop, or on a tiny / hidden helper window -> use the primary monitor,
        # otherwise the overlay would be anchored to that window and could end up off-screen
        if win is None or win.right - win.left < 400 or win.bottom - win.top < 300:
            m = sct.monitors[1]
            win = Window(0, "", m["left"], m["top"], m["left"] + m["width"], m["top"] + m["height"],
                         win.scale if win else 1.0)
        mon = _monitor_of(win, sct)
        if cfg.mode == "monitor":
            region = mon
        else:
            left, top = max(win.left, mon["left"]), max(win.top, mon["top"])
            right = min(win.right, mon["left"] + mon["width"])
            bottom = min(win.bottom, mon["top"] + mon["height"])
            region = {"left": left, "top": top, "width": right - left, "height": bottom - top}
        shot = sct.grab(region)
    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    if cfg.save_last_shot and last_shot:
        last_shot.parent.mkdir(parents=True, exist_ok=True)
        img.save(last_shot, quality=85)
    return img, win
