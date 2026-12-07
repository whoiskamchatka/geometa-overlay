"""The overlay app: hotkeys -> screenshot -> analysis -> overlay.

Threads:
  main    — tkinter (overlay) + event queue handling;
  hotkeys — RegisterHotKey + Windows message loop;
  asyncio — model providers (warmed up in advance).
"""
from __future__ import annotations

import asyncio
import ctypes
import dataclasses
import ctypes.wintypes as wt
import queue
import threading
import tkinter as tk
import traceback
from pathlib import Path

from . import capture
from .analyzer import Analyzer, place_line, usage_line
from .overlay import Overlay
from .settings import Hotkey, Settings, save_choices
from .settings_window import SettingsWindow

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
MOD_NOREPEAT = 0x4000
TOP_OFFSET = 140  # px at 100% scaling: below a browser's tabs and address bar


class HotkeyThread(threading.Thread):
    def __init__(self, events: queue.Queue, hotkeys: dict[str, Hotkey]):
        super().__init__(daemon=True, name="hotkeys")
        self.events = events
        self.hotkeys = hotkeys
        self.thread_id = None

    def run(self):
        self.thread_id = kernel32.GetCurrentThreadId()
        names = {}
        for hk_id, (name, hk) in enumerate(self.hotkeys.items(), 1):
            if not user32.RegisterHotKey(None, hk_id, MOD_NOREPEAT | hk.mods, hk.vk):
                print(f"! Could not register the '{name}' hotkey ({hk.text}) — another program "
                      f"(or another copy of this app) already uses it")
            names[hk_id] = name
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                self.events.put((names.get(msg.wParam), None))
        for hk_id in names:
            user32.UnregisterHotKey(None, hk_id)

    def stop(self):
        if self.thread_id:
            user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)


class App:
    def __init__(self, settings: Settings):
        self.settings = settings
        capture.set_dpi_aware()
        self.events: queue.Queue = queue.Queue()
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True, name="asyncio").start()
        self.analyzer = Analyzer(settings)
        self.loop.call_soon_threadsafe(self.analyzer.prewarm)
        self.hotkeys = HotkeyThread(self.events, settings.hotkeys)
        self.hotkeys.start()
        self.root = tk.Tk()
        self.overlay = Overlay(self.root, settings.overlay)
        self.busy = False
        self.settings_window: SettingsWindow | None = None

    def on_settings(self):
        if self.settings_window and self.settings_window.exists():
            self.settings_window.close()
            return
        self.settings_window = SettingsWindow(self.root, self.settings, self.apply_choices)

    def apply_choices(self, speed: int, accuracy: int, meta_only: bool):
        """New slider values: save them into config.toml and rebuild the analyzer."""
        s = self.settings
        if (speed, accuracy, meta_only) == (s.speed, s.accuracy, s.meta_only):
            return
        self.settings = dataclasses.replace(s, speed=speed, accuracy=accuracy, meta_only=meta_only)
        old = self.analyzer
        try:
            self.analyzer = Analyzer(self.settings)
        except Exception as e:
            self.settings, self.analyzer = s, old
            print(f"! could not apply the settings: {e}")
            return
        async def close_old(wait: float):
            await asyncio.sleep(wait)  # a running analysis finishes on the old analyzer
            await old.close()

        asyncio.run_coroutine_threadsafe(close_old(30 if self.busy else 0), self.loop)
        self.loop.call_soon_threadsafe(self.analyzer.prewarm)
        path = s.config_path or Path.cwd() / "config.toml"
        try:
            save_choices(path, {"speed": speed, "accuracy": accuracy, "meta_only": meta_only})
            saved = f"saved to {path}"
        except OSError as e:
            saved = f"not saved: {e}"
        print(f"Settings: {self.analyzer.label} ({saved})")

    def anchor(self, win: capture.Window) -> tuple[int, int]:
        """Top-right corner of the window, a little below the top (browser tabs and address bar)."""
        s = win.scale
        return win.right - int(16 * s), win.top + int(TOP_OFFSET * s)

    def on_analyze(self):
        if self.busy:
            return
        self.overlay.hide()
        self.root.update()  # the overlay must not end up in the screenshot
        img, win = capture.capture(self.settings.capture, self.settings.data_dir / "last_shot.jpg")
        anchor = self.anchor(win)
        self.busy = True
        self.overlay.show_loading(anchor)
        fut = asyncio.run_coroutine_threadsafe(self.analyzer.run(img), self.loop)
        fut.add_done_callback(lambda f: self.events.put(("result", (f, anchor))))

    def on_result(self, fut, anchor):
        self.busy = False
        try:
            final = fut.result()
        except Exception as e:
            traceback.print_exc()
            self.overlay.show_message(f"Error: {e}"[:200], anchor, 6)
            return
        if final is None:
            self.overlay.hide()  # no Street View on the screen
            print("no Street View")
            return
        fix = f" (metas said {final.corrected_from})" if final.corrected_from else ""
        print(f"{final.country} {final.confidence:.0%} ({final.secs:.1f} s, {usage_line(final.usage)}){fix}")
        for c in final.places:
            print(f"   {c['probability']:.0%} {place_line(c, final.country)} ({c['lat']:.2f}, {c['lon']:.2f})")
        self.overlay.show_final(final, anchor)

    def poll(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "analyze":
                    self.on_analyze()
                elif kind == "hide":
                    self.overlay.hide()
                elif kind == "settings":
                    self.on_settings()
                elif kind == "result":
                    self.on_result(*payload)
                elif kind == "quit":
                    self.quit()
                    return
        except queue.Empty:
            pass
        self.root.after(30, self.poll)

    def quit(self):
        print("Quitting...")
        self.hotkeys.stop()
        try:
            asyncio.run_coroutine_threadsafe(self.analyzer.close(), self.loop).result(timeout=5)
        except Exception:
            pass
        self.root.destroy()

    def run(self):
        keys = self.settings.hotkeys
        print(f"GeoMeta Overlay is running ({self.analyzer.label}).")
        extra = f", {keys['settings'].text} — settings" if "settings" in keys else ""
        print(f"{keys['analyze'].text} — analyze, {keys['hide'].text} — hide{extra}, {keys['quit'].text} — quit.")
        self.root.after(30, self.poll)
        self.root.mainloop()


def run(settings: Settings) -> None:
    missing = {"analyze", "hide", "quit"} - settings.hotkeys.keys()
    if missing:
        raise SystemExit(f"[hotkeys] is missing: {', '.join(sorted(missing))}")
    App(settings).run()
