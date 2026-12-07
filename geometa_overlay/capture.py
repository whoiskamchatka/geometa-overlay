"""Screenshot of the screen; in Google Maps the UI hints (address, URL, minimap) are blacked out."""
import ctypes
import ctypes.wintypes as wt
from dataclasses import dataclass
from pathlib import Path

import mss
from PIL import Image, ImageDraw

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


def is_google_maps(win: Window, keywords: list[str]) -> bool:
    return any(k.lower() in win.title.lower() for k in keywords)


def _monitor_of(win: Window, sct) -> dict:
    """The monitor the window centre is on."""
    cx, cy = (win.left + win.right) // 2, (win.top + win.bottom) // 2
    for m in sct.monitors[1:]:
        if m["left"] <= cx < m["left"] + m["width"] and m["top"] <= cy < m["top"] + m["height"]:
            return m
    return sct.monitors[1]


def _is_fullscreen(win: Window, mon: dict) -> bool:
    """Browser in F11 mode: the window covers the whole monitor (a maximized one leaves the taskbar)."""
    return (abs(win.left - mon["left"]) <= 2 and abs(win.top - mon["top"]) <= 2
            and abs(win.right - (mon["left"] + mon["width"])) <= 2
            and abs(win.bottom - (mon["top"] + mon["height"])) <= 2)


def mask_page(img: Image.Image, page: tuple[int, int, int, int], scale: float, cfg: CaptureSettings) -> None:
    """Blacks out the Google Maps UI; page is the page rectangle in image coordinates."""
    px0, py0, px1, py1 = page
    W, H = px1 - px0, py1 - py0
    d = ImageDraw.Draw(img)
    for m in cfg.masks:
        w = W if m.width is None else int(m.width * scale)
        h, x, y = int(m.height * scale), int(m.x * scale), int(m.y * scale)
        x0 = px0 + (x if "left" in m.corner else W - x - w)
        y0 = py0 + (y if "top" in m.corner else H - y - h)
        d.rectangle((x0, y0, x0 + w, y0 + h), fill="black")


def capture(cfg: CaptureSettings, last_shot: Path | None = None) -> tuple[Image.Image, Window]:
    """Captures the screen in any window. The UI is blacked out only in Google Maps.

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

    # the active window in image coordinates
    wx0 = max(win.left - region["left"], 0)
    wy0 = max(win.top - region["top"], 0)
    wx1 = min(win.right - region["left"], img.width)
    wy1 = min(win.bottom - region["top"], img.height)
    bar = 0
    if is_google_maps(win, cfg.window_title_keywords):  # hide the address and coordinates only in Google Maps
        bar = 0 if _is_fullscreen(win, mon) else int(cfg.browser_bar * win.scale)
        if bar:  # tabs and address bar — the URL has coordinates
            ImageDraw.Draw(img).rectangle((wx0, wy0, wx1, wy0 + bar), fill="black")
        mask_page(img, (wx0, wy0 + bar, wx1, wy1), win.scale, cfg)
    if cfg.mode != "monitor":
        img = img.crop((0, bar, img.width, img.height))

    if cfg.save_last_shot and last_shot:
        last_shot.parent.mkdir(parents=True, exist_ok=True)
        img.save(last_shot, quality=85)
    return img, win
