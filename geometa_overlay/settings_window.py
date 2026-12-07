"""Settings window (hotkey, Ctrl+F8 by default): "meta only" and the speed and accuracy sliders.

With "meta only" on, the sliders are greyed out: the answer comes only from the meta catalog.

While a slider moves, three bars show what that position gives per screenshot: time, accuracy
and tokens, each as one of five levels in green / yellow / red. Apply saves the choice into
config.toml and rebuilds the analyzer.
"""
from __future__ import annotations

import tkinter as tk
from typing import Callable

from . import estimate
from .plan import ACCURACY_NAMES, SPEED_NAMES, make_plan
from .settings import Settings

BG, PANEL, FG, DIM, ACCENT, LINE = "#15171c", "#1d2027", "#f2f2f2", "#9aa0aa", "#5aa9ff", "#2c313a"
FONT = "Segoe UI"
BAR_W, BAR_H, GAP = 250, 12, 3


class Bar:
    """A label, a bar of five segments and the level in words on the right."""

    def __init__(self, parent: tk.Widget, title: str):
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=4)
        tk.Label(row, text=title, bg=BG, fg=DIM, font=(FONT, 9), width=9, anchor="w").pack(side="left")
        self.canvas = tk.Canvas(row, width=BAR_W, height=BAR_H, bg=BG, highlightthickness=0)
        self.canvas.pack(side="left", padx=(0, 10))
        seg = (BAR_W - 4 * GAP) / 5
        self.segments = [(round(i * (seg + GAP)), round(i * (seg + GAP) + seg)) for i in range(5)]
        for x0, x1 in self.segments:
            self.canvas.create_rectangle(x0, 0, x1, BAR_H, fill=PANEL, width=0)
        self.parts = [self.canvas.create_rectangle(x0, 0, x0, BAR_H, fill=PANEL, width=0)
                      for x0, _ in self.segments]
        self.value = tk.Label(row, text="", bg=BG, fg=FG, font=(FONT, 10, "bold"), anchor="w", width=12)
        self.value.pack(side="left")
        self.detail = tk.Label(row, text="", bg=BG, fg=DIM, font=(FONT, 9), anchor="w", width=7)
        self.detail.pack(side="left")

    def set(self, fill: float, word: str, color: str, detail: str = "") -> None:
        end = BAR_W * min(max(fill, 0.02), 1.0)
        for part, (x0, x1) in zip(self.parts, self.segments):
            right = min(x1, end)
            self.canvas.coords(part, x0, 0, max(x0, right), BAR_H)
            self.canvas.itemconfig(part, fill=color, state="normal" if right > x0 else "hidden")
        self.value.config(text=word, fg=color)
        self.detail.config(text=detail)


class SettingsWindow:
    def __init__(self, root: tk.Tk, settings: Settings, on_apply: Callable[[int, int, bool], None]):
        self.settings = settings
        self.on_apply = on_apply
        self.win = w = tk.Toplevel(root)
        w.title("GeoMeta Overlay settings")
        w.configure(bg=BG, padx=18, pady=14)
        w.resizable(False, False)
        w.attributes("-topmost", True)
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda _e: self.close())

        self.speed = tk.IntVar(value=settings.speed)
        self.accuracy = tk.IntVar(value=settings.accuracy)
        self.meta_only = tk.BooleanVar(value=settings.meta_only)
        tk.Checkbutton(w, text="Meta only: answer only from the meta catalog (no AI guess, no map dot)",
                       variable=self.meta_only, command=self.update, bg=BG, fg=FG, selectcolor=PANEL,
                       activebackground=BG, activeforeground=FG, font=(FONT, 10), anchor="w",
                       highlightthickness=0, bd=0).pack(fill="x", pady=(0, 10))
        self.scales: list[tk.Scale] = []
        self.speed_name = self._slider("Speed", self.speed)
        self.accuracy_name = self._slider("Accuracy", self.accuracy)

        tk.Frame(w, bg=LINE, height=1).pack(fill="x", pady=10)
        self._title("Per screenshot")
        self.bars = [Bar(w, "Time"), Bar(w, "Accuracy"), Bar(w, "Tokens")]
        self.plan_text = tk.Label(w, text="", bg=BG, fg=DIM, font=(FONT, 8), justify="left",
                                  anchor="w", wraplength=420)
        self.plan_text.pack(fill="x", pady=(8, 0))

        buttons = tk.Frame(w, bg=BG)
        buttons.pack(fill="x", pady=(12, 0))
        for text, cmd, color in (("Apply", self.apply, ACCENT), ("Cancel", self.close, PANEL)):
            tk.Button(buttons, text=text, command=cmd, bg=color, fg=FG, activebackground=color,
                      activeforeground=FG, font=(FONT, 10), bd=0, padx=16, pady=4).pack(side="right", padx=(6, 0))
        self.update()
        w.focus_force()

    def _title(self, text: str) -> None:
        tk.Label(self.win, text=text, bg=BG, fg=ACCENT, font=(FONT, 10, "bold"), anchor="w").pack(fill="x", pady=(0, 4))

    def _slider(self, title: str, var: tk.IntVar) -> tk.Label:
        self._title(title)
        row = tk.Frame(self.win, bg=BG)
        row.pack(fill="x", pady=(0, 8))
        scale = tk.Scale(row, from_=1, to=5, orient="horizontal", variable=var, showvalue=False, length=300,
                         command=lambda _v: self.update(), bg=BG, fg=FG, troughcolor=PANEL, activebackground=ACCENT,
                         highlightthickness=0, bd=0, sliderlength=22)
        scale.pack(side="left")
        self.scales.append(scale)
        name = tk.Label(row, text="", bg=BG, fg=FG, font=(FONT, 10), width=10, anchor="w")
        name.pack(side="left", padx=(10, 0))
        return name

    def update(self) -> None:
        s, a, meta = int(self.speed.get()), int(self.accuracy.get()), bool(self.meta_only.get())
        for scale in self.scales:
            scale.config(state="disabled" if meta else "normal", troughcolor=BG if meta else PANEL)
        self.speed_name.config(text="-" if meta else f"{s}  {SPEED_NAMES[s]}", fg=DIM if meta else FG)
        self.accuracy_name.config(text="-" if meta else f"{a}  {ACCURACY_NAMES[a]}", fg=DIM if meta else FG)
        o = estimate.outlook(s, a, meta)
        details = (f"~{o.secs:.0f} s", "", f"~{estimate.tokens_text(o.total_tokens)}")
        for bar, fill, word, color, detail in zip(self.bars, o.fills, o.words, o.colors, details):
            bar.set(fill, word, color, detail)
        self.plan_text.config(text="How: " + make_plan(s, a, meta).summary)

    def apply(self) -> None:
        self.on_apply(int(self.speed.get()), int(self.accuracy.get()), bool(self.meta_only.get()))
        self.close()

    def close(self) -> None:
        self.win.destroy()

    def exists(self) -> bool:
        try:
            return bool(self.win.winfo_exists())
        except tk.TclError:
            return False
