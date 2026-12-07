"""Settings window (hotkey, Ctrl+F8 by default): level + speed and accuracy sliders.

While a slider moves, three bars show what that position will cost per screenshot:
time, the share of right countries, and tokens. Apply saves the choice into config.toml and
rebuilds the analyzer.
"""
from __future__ import annotations

import tkinter as tk
from typing import Callable

from . import estimate
from .plan import ACCURACY_NAMES, SPEED_NAMES, make_plan
from .settings import LEVELS, Settings

BG, PANEL, FG, DIM, ACCENT, LINE = "#15171c", "#1d2027", "#f2f2f2", "#9aa0aa", "#5aa9ff", "#2c313a"
FONT = "Segoe UI"
BAR_W, BAR_H = 260, 10

LEVEL_TEXT = {"country": "Country", "region": "Region", "city": "City"}
SOURCE_TEXT = {
    "measured": "measured with your models",
    "calibrated": "from your calibration, adjusted",
    "rough": "rough numbers; run `geometa calibrate` for real ones",
}


class Bar:
    """A label, a thin bar and the value on the right."""

    def __init__(self, parent: tk.Widget, title: str, color: str):
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=4)
        tk.Label(row, text=title, bg=BG, fg=DIM, font=(FONT, 9), width=9, anchor="w").pack(side="left")
        self.canvas = tk.Canvas(row, width=BAR_W, height=BAR_H, bg=PANEL, highlightthickness=0)
        self.canvas.pack(side="left", padx=(0, 10))
        self.fill = self.canvas.create_rectangle(0, 0, 0, BAR_H, fill=color, width=0)
        self.value = tk.Label(row, text="", bg=BG, fg=FG, font=(FONT, 9, "bold"), anchor="w")
        self.value.pack(side="left")

    def set(self, share: float, text: str) -> None:
        self.canvas.coords(self.fill, 0, 0, int(BAR_W * min(max(share, 0.02), 1.0)), BAR_H)
        self.value.config(text=text)


class SettingsWindow:
    def __init__(self, root: tk.Tk, settings: Settings, on_apply: Callable[[str, int, int], None]):
        self.settings = settings
        self.on_apply = on_apply
        self.points = estimate.load_calibration(settings.data_dir)
        self.win = w = tk.Toplevel(root)
        w.title("GeoMeta Overlay settings")
        w.configure(bg=BG, padx=18, pady=14)
        w.resizable(False, False)
        w.attributes("-topmost", True)
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda _e: self.close())

        self.level = tk.StringVar(value=settings.level)
        self.speed = tk.IntVar(value=settings.speed)
        self.accuracy = tk.IntVar(value=settings.accuracy)

        self._title("What to find")
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", pady=(0, 10))
        for lv in LEVELS:
            tk.Radiobutton(row, text=LEVEL_TEXT[lv], value=lv, variable=self.level, command=self.update,
                           bg=PANEL, fg=FG, selectcolor="#2b4a6e", activebackground=PANEL, activeforeground=FG,
                           font=(FONT, 10), indicatoron=False, padx=14, pady=4, bd=0,
                           highlightthickness=0).pack(side="left", padx=(0, 6))

        self.speed_name = self._slider("Speed", self.speed, SPEED_NAMES)
        self.accuracy_name = self._slider("Accuracy", self.accuracy, ACCURACY_NAMES)

        tk.Frame(w, bg=LINE, height=1).pack(fill="x", pady=10)
        self._title("Per screenshot")
        self.time_bar = Bar(w, "Time", ACCENT)
        self.acc_bar = Bar(w, "Accuracy", "#4cd07d")
        self.tok_bar = Bar(w, "Tokens", "#f0b542")
        self.plan_text = tk.Label(w, text="", bg=BG, fg=DIM, font=(FONT, 8), justify="left",
                                  anchor="w", wraplength=420)
        self.plan_text.pack(fill="x", pady=(8, 0))
        self.source_text = tk.Label(w, text="", bg=BG, fg=DIM, font=(FONT, 8, "italic"), anchor="w")
        self.source_text.pack(fill="x")

        buttons = tk.Frame(w, bg=BG)
        buttons.pack(fill="x", pady=(12, 0))
        for text, cmd, color in (("Apply", self.apply, ACCENT), ("Cancel", self.close, PANEL)):
            tk.Button(buttons, text=text, command=cmd, bg=color, fg=FG, activebackground=color,
                      activeforeground=FG, font=(FONT, 10), bd=0, padx=16, pady=4).pack(side="right", padx=(6, 0))
        self.update()
        w.focus_force()

    def _title(self, text: str) -> None:
        tk.Label(self.win, text=text, bg=BG, fg=ACCENT, font=(FONT, 10, "bold"), anchor="w").pack(fill="x", pady=(0, 4))

    def _slider(self, title: str, var: tk.IntVar, names: dict[int, str]) -> tk.Label:
        self._title(title)
        row = tk.Frame(self.win, bg=BG)
        row.pack(fill="x", pady=(0, 8))
        tk.Scale(row, from_=1, to=5, orient="horizontal", variable=var, showvalue=False, length=300,
                 command=lambda _v: self.update(), bg=BG, fg=FG, troughcolor=PANEL, activebackground=ACCENT,
                 highlightthickness=0, bd=0, sliderlength=22).pack(side="left")
        name = tk.Label(row, text="", bg=BG, fg=FG, font=(FONT, 10), width=10, anchor="w")
        name.pack(side="left", padx=(10, 0))
        return name

    def update(self) -> None:
        level, s, a = self.level.get(), int(self.speed.get()), int(self.accuracy.get())
        self.speed_name.config(text=f"{s} · {SPEED_NAMES[s]}")
        self.accuracy_name.config(text=f"{a} · {ACCURACY_NAMES[a]}")
        e = estimate.estimate(self.settings, level, s, a, self.points)
        self.time_bar.set(e.secs / 12, f"~{e.secs:.1f} s")
        acc = f"~{e.top1:.0%} right country" + (f", ~{e.km:.0f} km" if e.km is not None else "")
        self.acc_bar.set((e.top1 - 0.5) / 0.5, acc)
        tok = f"~{estimate.tokens_text(e.new_tokens)} new / {estimate.tokens_text(e.tokens)} total"
        if e.cost_usd:
            tok += f", ~${e.cost_usd:.3f}"
        self.tok_bar.set(e.new_tokens / 10000, tok)
        self.plan_text.config(text="How: " + make_plan(level, s, a).summary)
        self.source_text.config(text=SOURCE_TEXT[e.source])

    def apply(self) -> None:
        self.on_apply(self.level.get(), int(self.speed.get()), int(self.accuracy.get()))
        self.close()

    def close(self) -> None:
        self.win.destroy()

    def exists(self) -> bool:
        try:
            return bool(self.win.winfo_exists())
        except tk.TclError:
            return False
