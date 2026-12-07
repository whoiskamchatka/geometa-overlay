"""Transparent panel on top of all windows. Clicks pass through it, it never takes focus.

Shows only the FINAL answer: country + its map with the dot + place names + metas.
"""
import ctypes
import tkinter as tk

from PIL import ImageTk

from . import country_map
from .analyzer import CHECKLIST, Final, place_line
from .settings import OverlaySettings

user32 = ctypes.windll.user32
GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x80000, 0x20
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80, 0x08000000

BG, FG, DIM, ACCENT, GOOD, WARN = "#15171c", "#f2f2f2", "#9aa0aa", "#5aa9ff", "#4cd07d", "#f0b542"
LINE = "#2c313a"
FONT = "Segoe UI"
WIDTH = 440


class Overlay:
    def __init__(self, root: tk.Tk, cfg: OverlaySettings):
        self.root = root
        self.cfg = cfg
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-alpha", cfg.alpha)
        root.configure(bg=BG)
        self.frame = tk.Frame(root, bg=BG, padx=16, pady=12, highlightthickness=1,
                              highlightbackground=LINE)
        self.frame.pack(fill="both", expand=True)
        root.withdraw()
        root.update_idletasks()
        hwnd = user32.GetParent(root.winfo_id())
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                              style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        self._hide_job = None
        self._map_img = None  # tk loses the picture without a live reference

    # --- helpers ---
    def _clear(self):
        for w in self.frame.winfo_children():
            w.destroy()

    def _label(self, text, size=10, color=FG, bold=False, wrap=WIDTH - 32, pady=0, parent=None):
        tk.Label(parent or self.frame, text=text, bg=BG, fg=color,
                 font=(FONT, size, "bold" if bold else "normal"),
                 justify="left", anchor="w", wraplength=wrap).pack(fill="x", pady=pady)

    def _line(self):
        tk.Frame(self.frame, bg=LINE, height=1).pack(fill="x", pady=7)

    def _show_at(self, anchor: tuple[int, int] | None, seconds: float | None):
        self.root.update_idletasks()
        if anchor:
            x, y = anchor
            w, h = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
            # keep the panel inside the virtual screen whatever the anchor is
            vx, vy = self.root.winfo_vrootx(), self.root.winfo_vrooty()
            vw, vh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            left = min(max(x - w, vx), vx + vw - w)
            top = min(max(y, vy), max(vy, vy + vh - h))
            self.root.geometry(f"+{left}+{top}")
        self.root.deiconify()
        self.root.lift()
        if self._hide_job:
            self.root.after_cancel(self._hide_job)
            self._hide_job = None
        if seconds:
            self._hide_job = self.root.after(int(seconds * 1000), self.hide)

    # --- public ---
    def hide(self):
        self.root.withdraw()

    def show_loading(self, anchor):
        self._clear()
        self._label("Analyzing…", 13, ACCENT, bold=True)
        self._label("reading metas and placing it on the map", 9, DIM)
        self._show_at(anchor, 90)

    def show_message(self, text, anchor, seconds=3):
        self._clear()
        self._label(text, 11, DIM)
        self._show_at(anchor, seconds)

    def show_final(self, f: Final, anchor):
        self._clear()

        # country
        color = GOOD if f.confidence >= 0.6 else WARN if f.confidence >= 0.25 else DIM
        self._label(f.country, 20, FG, bold=True)
        toks = f.usage.total_input + f.usage.output_tokens
        self._label(f"{f.confidence:.0%} confident  ·  {f.secs:.1f} s  ·  {toks / 1000:.0f}k tokens", 10, color, bold=True)
        if f.corrected_from:
            self._label(f"metas pointed to {f.corrected_from} — corrected by the location", 9, WARN)
        others = "   ".join(f"{c} {p:.0%}" for c, p in f.others if p >= 0.01)
        if others:
            self._label(f"also possible: {others}", 9, DIM)

        # map of the country with the dots
        img = country_map.render(f.country, [(c["lat"], c["lon"]) for c in f.points], width=WIDTH - 34)
        if img is not None:
            self._map_img = ImageTk.PhotoImage(img)
            tk.Label(self.frame, image=self._map_img, bg=BG, bd=0).pack(pady=(8, 6))

        # place names
        for i, c in enumerate(f.places):
            row = tk.Frame(self.frame, bg=BG)
            row.pack(fill="x")
            main = i == 0
            on_map = c["country"] == f.country
            tk.Label(row, text="●" if on_map else "○", bg=BG,
                     fg=country_map.MAIN if main else country_map.OTHER,
                     font=(FONT, 12 if main else 10)).pack(side="left")
            tk.Label(row, text=f" {place_line(c, f.country)}", bg=BG, fg=FG if main else DIM,
                     font=(FONT, 12 if main else 10, "bold" if main else "normal"),
                     anchor="w", justify="left", wraplength=WIDTH - 110).pack(side="left")
            tk.Label(row, text=f"{c['probability']:.0%}", bg=BG, fg=DIM, font=(FONT, 10)).pack(side="right")
        for cl in f.clues:
            self._label(f"• {cl['clue']} → {cl['points_to']}", 9, DIM)
        if f.locate_error:
            self._label(f"location not found: {f.locate_error}"[:150], 9, WARN)

        # driving side / script
        side = {"left": "left-hand traffic", "right": "right-hand traffic"}.get(f.seen.get("driving_side"))
        scripts = [s for s in f.seen.get("scripts", []) if s != "latin"]
        sun = {"north": "sun in the north: southern hemisphere",
               "south": "sun in the south: northern hemisphere"}.get(f.seen.get("sun"))
        base = ", ".join(x for x in [side, scripts and "script: " + ", ".join(scripts), sun] if x)
        if base:
            self._label(base, 9, DIM, pady=(4, 0))

        # metas that support the final country
        metas = f.metas[:4]
        if metas:
            self._line()
            self._label("Metas", 10, ACCENT, bold=True)
            for e in metas:
                self._label(f"+{e.points:.1f}  {e.text}", 9, FG, pady=(0, 3))

        # the map-spot model's checklist: what it saw, item by item (far and blurry things too)
        seen_items = [(CHECKLIST[k], v) for k, v in f.checklist.items() if k in CHECKLIST][:6]
        if seen_items:
            self._line()
            self._label("Seen", 10, ACCENT, bold=True)
            for name, text in seen_items:
                self._label(f"{name}: {text}"[:110], 9, DIM, pady=(0, 2))
        if f.meta_only:
            self._label("meta only: no AI guess, no map dot", 8, DIM, pady=(4, 0))
        self._show_at(anchor, self.cfg.seconds)
