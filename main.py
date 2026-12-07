"""GeoMeta Overlay — entry point.

    python main.py

F8            — analyze the screen (any window; nothing is shown if there is no Street View)
F9            — hide the overlay
Ctrl+Shift+F8 — quit

Threads:
  main    — tkinter (overlay) + event queue handling;
  hotkeys — RegisterHotKey + Windows message loop;
  asyncio — Claude clients (warmed up in advance).
"""
import asyncio
import ctypes
import ctypes.wintypes as wt
import queue
import threading
import tkinter as tk
import traceback

import capture
import config
from analyzer import Analyzer, place_line
from overlay import Overlay

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x2, 0x4, 0x4000
HK_ANALYZE, HK_HIDE, HK_QUIT = 1, 2, 3


class HotkeyThread(threading.Thread):
    def __init__(self, events: queue.Queue):
        super().__init__(daemon=True, name="hotkeys")
        self.events = events
        self.thread_id = None

    def run(self):
        self.thread_id = kernel32.GetCurrentThreadId()
        keys = [
            (HK_ANALYZE, MOD_NOREPEAT, config.HOTKEY_ANALYZE, "analyze"),
            (HK_HIDE, MOD_NOREPEAT, config.HOTKEY_HIDE, "hide"),
            (HK_QUIT, MOD_NOREPEAT | MOD_CONTROL | MOD_SHIFT, config.HOTKEY_ANALYZE, "quit"),
        ]
        names = {}
        for hk_id, mods, vk, name in keys:
            if not user32.RegisterHotKey(None, hk_id, mods, vk):
                print(f"! Could not register the '{name}' hotkey — another program (or another copy "
                      f"of this app) already uses it")
            names[hk_id] = name
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                self.events.put((names.get(msg.wParam), None))
        for hk_id, *_ in keys:
            user32.UnregisterHotKey(None, hk_id)

    def stop(self):
        if self.thread_id:
            user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)


class App:
    def __init__(self):
        capture.set_dpi_aware()
        self.events: queue.Queue = queue.Queue()
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True, name="asyncio").start()
        self.analyzer = Analyzer(config.MODEL, config.EFFORT, config.LOCATE_MODEL, config.LOCATE_EFFORT,
                                 parallel=config.PARALLEL_STAGES)
        self.loop.call_soon_threadsafe(self.analyzer.prewarm)
        self.hotkeys = HotkeyThread(self.events)
        self.hotkeys.start()
        self.root = tk.Tk()
        self.overlay = Overlay(self.root)
        self.busy = False

    def anchor(self, win: capture.Window) -> tuple[int, int]:
        """Top-right corner of the window, below the browser address bar."""
        s = win.scale
        return win.right - int(16 * s), win.top + int((config.BROWSER_BAR + 12) * s)

    def on_analyze(self):
        if self.busy:
            return
        self.overlay.hide()
        self.root.update()  # the overlay must not end up in the screenshot
        img, win = capture.capture()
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
        print(f"{final.country} {final.confidence:.0%} ({final.secs:.1f} s){fix}")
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
        print("GeoMeta Overlay is running. F8 — analyze, F9 — hide, Ctrl+Shift+F8 — quit.")
        self.root.after(30, self.poll)
        self.root.mainloop()


if __name__ == "__main__":
    App().run()
