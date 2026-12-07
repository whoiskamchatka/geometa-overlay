"""Speed and accuracy sliders -> what the analyzer actually does for one screenshot.

Two independent sliders, 1..5 each. Tokens are not a slider: they are the price of the chosen
combination, shown next to it (see estimate.py).

                 accuracy low                    accuracy high
  speed high     small model, one call: cheap    strong model, several answers at once
                                                 (voting): fast and accurate, many tokens
  speed low      one cheap pass                  a second look only on hard frames:
                                                 accurate and economical, slower

What the sliders turn:
  - image size sent to the model;
  - model tier per stage (fast / base / strong; base = the model from config.toml);
  - effort of the locate stage;
  - stages one after another (the locator gets the meta hint) or at the same time;
  - votes: several locate calls at once, each looking at the photo differently, merged;
  - refine: a second, closer look when the answer is unsure (or always).
"""
from __future__ import annotations

from dataclasses import dataclass

SCALE = (1, 2, 3, 4, 5)
SPEED_NAMES = {1: "slowest", 2: "slow", 3: "normal", 4: "fast", 5: "fastest"}
ACCURACY_NAMES = {1: "rough", 2: "light", 3: "normal", 4: "careful", 5: "maximum"}
LEGACY_SPEED = {"eco": 2, "balanced": 3, "fast": 4, "max": 5}
TIERS = ("fast", "base", "strong")


@dataclass(frozen=True)
class Plan:
    level: str
    speed: int
    accuracy: int
    locate: bool            # run the locate stage (always on region/city)
    parallel: bool          # eyes and locate at the same time; the locator gets no hint
    image_side: int         # longest side of the image sent to the models, px
    eyes_tier: str
    locate_tier: str
    locate_effort: str | None   # None = the effort from config.toml
    votes: int              # locate calls at once, merged into one answer
    refine: str             # "never" | "unsure" | "always"
    unsure_below: float     # refine when the final confidence is below this
    refine_tier: str

    @property
    def summary(self) -> str:
        parts = [f"image {self.image_side}px", f"eyes {self.eyes_tier}"]
        if self.locate:
            mode = "at once" if self.parallel else "after eyes"
            parts.append(f"locate {self.locate_tier} {mode}")
            if self.locate_effort:
                parts.append(f"effort {self.locate_effort}")
            if self.votes > 1:
                parts.append(f"{self.votes} votes")
            if self.refine == "always":
                parts.append(f"second look ({self.refine_tier}) always")
            elif self.refine == "unsure":
                parts.append(f"second look ({self.refine_tier}) below {self.unsure_below:.0%}")
        return ", ".join(parts)


def scale_value(name: str, value) -> int:
    """1..5; the old speed names (eco, balanced, fast, max) are still accepted."""
    if isinstance(value, str):
        v = value.strip().lower()
        if name == "speed" and v in LEGACY_SPEED:
            return LEGACY_SPEED[v]
        if v.isdigit():
            value = int(v)
    if isinstance(value, bool) or not isinstance(value, int) or value not in SCALE:
        extra = " (or eco, balanced, fast, max)" if name == "speed" else ""
        raise ValueError(f"{name} must be 1..5{extra}; got {value!r}")
    return value


def make_plan(level: str, speed: int, accuracy: int) -> Plan:
    s, a = speed, accuracy
    # On the country level a locate pass is only worth its tokens when accuracy matters:
    # the map spot catches meta-scan mistakes between neighbours.
    locate = level != "country" or a >= 4
    parallel = locate and s >= 4

    image_side = {1: 1024, 2: 1280}.get(a, 1568)
    if s == 5 and a <= 3:
        image_side = min(image_side, 1280)

    # the fastest position avoids slower models unless the user asks for top accuracy
    eyes_tier = "fast" if a == 1 or (s == 5 and a <= 3) else "base"
    locate_tier = "fast" if a == 1 else "strong" if a == 5 and s <= 4 else "base"
    # more thinking costs time: only when the user is ready to wait
    locate_effort = "medium" if a >= 4 and s <= 2 else None

    # Fast and accurate: several answers at once instead of one after another.
    votes = 1
    if parallel and a >= 4:
        votes = 2 if a == 4 else 3

    # Slower: a second look on hard frames. The slower and the more accurate, the more frames
    # count as hard; at the very top every frame gets one.
    if not locate or s >= 4 or a == 1:
        refine, unsure_below = "never", 0.0
    elif a == 5 and s == 1:
        refine, unsure_below = "always", 1.0
    else:
        refine = "unsure"
        unsure_below = round(min(max({2: 0.2, 3: 0.3, 4: 0.45, 5: 0.6}[a] + (3 - s) * 0.1, 0.2), 0.9), 2)
    refine_tier = "strong" if a >= 4 else "base"

    return Plan(level=level, speed=s, accuracy=a, locate=locate, parallel=parallel,
                image_side=image_side, eyes_tier=eyes_tier, locate_tier=locate_tier,
                locate_effort=locate_effort, votes=votes, refine=refine,
                unsure_below=unsure_below, refine_tier=refine_tier)
