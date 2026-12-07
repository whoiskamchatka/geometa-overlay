"""What a slider position gives: time, accuracy and tokens as five levels each.

No measuring on the user's side: a simple built-in model (rough seconds and tokens per call,
fitted to runs with Claude Code, and "how good are the looks") is cut into five levels, shown
as words and green / yellow / red. The bars under them are filled by the same model on a log
scale, so every slider step moves them. The levels compare positions with each other; they do
not promise exact seconds.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

from .plan import SCALE, Plan, make_plan

# one round through Claude Code, seconds: about the same for every model (measured 2.8-3.7 s);
# thinking adds time; waiting for the slowest of several answers at once adds a little
LOCATE_S = {"fast": 2.8, "base": 2.2, "strong": 2.6}
EYES_S = 1.3                       # the catalog checklist (main model, the catalog cached)
BRIEF_S = 0.9
SECOND_LOOK_S = 2.0                # a second look carries the first answer: about two calls
THINK_S = {"low": 0.0, "medium": 0.0, "high": 2.5}
EXTRA_LOOK_S = 0.08
OVERHEAD_S = 0.3

# tokens per call
IMAGE_TOKENS = {768: 500, 1568: 1850}
CROP_TOKENS = 1100                 # an enlarged part of the screenshot
CATALOG_TOKENS = 30000             # eyes system prompt (the feature catalog)
LOCATE_SYSTEM_TOKENS = 3500
EYES_OUT, LOCATE_OUT, BRIEF_OUT = 350, 250, 120
THINKING_OUT = {"low": 0, "medium": 0, "high": 600}

# how good a look is
LOOK = {"fast": 1.5, "base": 3.0, "strong": 4.3}

TIME_WORDS = {1: "instant", 2: "quick", 3: "a few seconds", 4: "slow", 5: "very slow"}
ACCURACY_WORDS = {1: "rough", 2: "okay", 3: "good", 4: "high", 5: "best"}
TOKEN_WORDS = {1: "very few", 2: "few", 3: "some", 4: "many", 5: "a lot"}

# level -> colour; for time and tokens 1 is good (green), for accuracy 5 is good
GREEN_TO_RED = {1: "#4cd07d", 2: "#a6d24a", 3: "#f0c541", 4: "#f08a3c", 5: "#e8544e"}
RED_TO_GREEN = {k: GREEN_TO_RED[6 - k] for k in SCALE}

# upper bounds of levels 1..4 (level 5 is anything above)
TIME_CUTS = (4.0, 7.0, 12.0, 18.0)
SCORE_CUTS = (2.0, 3.6, 4.6, 5.6)
TOKEN_CUTS = (6000, 20000, 60000, 140000)


@dataclass(frozen=True)
class Outlook:
    time: int        # 1 instant .. 5 very slow
    accuracy: int    # 1 rough .. 5 best
    tokens: int      # 1 very few .. 5 a lot
    fills: tuple[float, float, float] = (0.0, 0.0, 0.0)   # bar lengths 0..1: time, accuracy, tokens
    secs: float = 0.0
    total_tokens: int = 0

    @property
    def words(self) -> tuple[str, str, str]:
        return TIME_WORDS[self.time], ACCURACY_WORDS[self.accuracy], TOKEN_WORDS[self.tokens]

    @property
    def colors(self) -> tuple[str, str, str]:
        return GREEN_TO_RED[self.time], RED_TO_GREEN[self.accuracy], GREEN_TO_RED[self.tokens]


def _locate_call_s(plan: Plan) -> float:
    return LOCATE_S[plan.tier] * (BRIEF_S if plan.brief else 1.0) + THINK_S[plan.effort]


def seconds(plan: Plan) -> float:
    loc = _locate_call_s(plan) * (1 + EXTRA_LOOK_S * (plan.votes - 1))
    if plan.eyes:
        n = len(plan.eyes_looks)
        # one request with n images reads and writes more than one with a single image
        eyes = EYES_S * (1 + (0.25 if plan.eyes_together else EXTRA_LOOK_S) * (n - 1))
        secs = max(eyes, loc) if plan.parallel else eyes + loc
    else:
        secs = loc
    secs += plan.second_looks * (LOCATE_S[plan.tier] * SECOND_LOOK_S + THINK_S[plan.effort])
    return secs + OVERHEAD_S


def tokens(plan: Plan) -> float:
    """All tokens of one screenshot, cached system prompts included (what the usage line shows)."""
    def image(view: str) -> int:
        return IMAGE_TOKENS[plan.image_side] if view == "full" else min(CROP_TOKENS, IMAGE_TOKENS[plan.image_side])

    out = (BRIEF_OUT if plan.brief else LOCATE_OUT) + THINKING_OUT[plan.effort]
    if plan.eyes_together:   # one request with all parts as images: the catalog once
        t = CATALOG_TOKENS + sum(image(v) for v in plan.eyes_looks) + 2 * EYES_OUT if plan.eyes else 0
    else:
        t = sum(CATALOG_TOKENS + image(v) + EYES_OUT for v in plan.eyes_looks)
    t += sum(LOCATE_SYSTEM_TOKENS + image(v) + 150 + out for v in plan.looks)
    t += plan.second_looks * (LOCATE_SYSTEM_TOKENS + image("full") + 600 + LOCATE_OUT + THINKING_OUT[plan.effort])
    return t


def score(plan: Plan) -> float:
    """How good the answer is likely to be: the model counts most, then the extra looks."""
    if plan.meta_only:   # the catalog on every part, no AI guess: good on meta-rich coverage only
        return 3.8 + 0.2 * (len(plan.eyes_looks) - 1)
    s = LOOK[plan.tier] + {"low": 0.0, "medium": 0.4, "high": 0.8}[plan.effort]
    s += 0.8 if plan.eyes else 0.0                      # the meta catalog
    s += 0.15 * (len(plan.eyes_looks) - 1) if plan.eyes else 0.0   # ... also on enlarged parts
    s += 0.2 if plan.eyes and not plan.parallel else 0.0    # the locator gets the meta hint
    s += 0.35 * (plan.votes - 1)
    s += 0.5 * min(plan.second_looks, 1) + 0.2 * max(plan.second_looks - 1, 0)
    s -= 0.5 if plan.image_side < 1000 else 0.0
    s -= 0.2 if plan.brief else 0.0
    return s


MEASURES = (seconds, score, tokens)


def _level(value: float, cuts: tuple[float, ...]) -> int:
    return 1 + sum(value > c for c in cuts)


@lru_cache(maxsize=None)
def _ranges() -> tuple[tuple[float, float], ...]:
    plans = [make_plan(s, a) for s in SCALE for a in SCALE]
    return tuple((min(f(p) for p in plans), max(f(p) for p in plans)) for f in MEASURES)


def _fill(value: float, lo: float, hi: float) -> float:
    """0.1..1 on a log scale: twice as much looks like the same step anywhere on the bar."""
    lo, hi, value = math.log(max(lo, 0.1)), math.log(max(hi, 0.1)), math.log(max(value, 0.1))
    return round(min(max(0.1 + 0.9 * (value - lo) / (hi - lo), 0.05), 1.0), 3)


def outlook(speed: int, accuracy: int, meta_only: bool = False) -> Outlook:
    p = make_plan(speed, accuracy, meta_only)
    values = tuple(f(p) for f in MEASURES)
    fills = tuple(_fill(v, lo, hi) for v, (lo, hi) in zip(values, _ranges()))
    return Outlook(time=_level(values[0], TIME_CUTS), accuracy=_level(values[1], SCORE_CUTS),
                   tokens=_level(values[2], TOKEN_CUTS), fills=fills,
                   secs=round(values[0], 1), total_tokens=int(values[2]))


def tokens_text(n: float) -> str:
    return f"{n / 1000:.1f}k" if n < 10000 else f"{n / 1000:.0f}k"


def line(o: Outlook) -> str:
    t, a, k = o.words
    return f"time: {t} (~{o.secs:.0f} s) | accuracy: {a} | tokens: {k} (~{tokens_text(o.total_tokens)})"
