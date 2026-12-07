"""What a slider position will cost: time, accuracy and tokens per screenshot.

Three sources, best first:
  measured     — `geometa calibrate` ran exactly this position with your models;
  calibrated   — the nearest measured position, adjusted by the rough model below;
  rough        — a built-in model from the project's own measurements with Claude Sonnet
                 (low effort) on Claude Code. Run `geometa calibrate` to replace it.

Accuracy is the share of screenshots with the right country. The median distance in km is
known only from a calibration with exact spots (eval/labels.csv).
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .plan import SCALE, Plan, make_plan
from .settings import Settings

CALIBRATION_FILE = "calibration.json"

# --- the rough model (seconds per call, tokens per call), from runs with Sonnet / low effort
EYES_S = {"fast": 0.8, "base": 1.2, "strong": 2.4}
LOCATE_S = {"fast": 1.4, "base": 2.3, "strong": 4.0}
OVERHEAD_S = 0.3
EFFORT_MEDIUM = 1.6
SIDE_TIME = {1024: 0.85, 1280: 0.92, 1568: 1.0}
EXTRA_VOTE_TIME = 0.15            # waiting for the slowest of N answers
# share of frames whose top spot is below threshold t; measured: t=0.3 -> 1/8, t=0.45 -> 5/8

IMAGE_TOKENS = {1024: 800, 1280: 1250, 1568: 1850}  # a 16:9 screenshot
EYES_SYSTEM_TOKENS = 28000        # the feature catalog; cached after the first call
LOCATE_SYSTEM_TOKENS = 3500
EYES_OUT, LOCATE_OUT, TEXT_IN = 300, 250, 150


@dataclass
class Estimate:
    secs: float
    top1: float                  # share of screenshots with the right country
    tokens: int                  # all tokens per screenshot, cached ones included
    new_tokens: int              # without cached system prompts: what weighs on the limits
    km: float | None = None      # median distance, only from a calibration with exact spots
    cost_usd: float | None = None
    source: str = "rough"        # measured | calibrated | rough


def second_look_share(plan: Plan) -> float:
    if plan.refine == "always":
        return 1.0
    if plan.refine == "unsure":
        return min(1.0, max(0.05, 3 * (plan.unsure_below - 0.25)))
    return 0.0


def rough(plan: Plan, eyes_system_tokens: int = EYES_SYSTEM_TOKENS) -> Estimate:
    side = SIDE_TIME[plan.image_side]
    eyes = EYES_S[plan.eyes_tier] * side
    second = second_look_share(plan)
    secs = eyes
    if plan.locate:
        loc = LOCATE_S[plan.locate_tier] * side * (EFFORT_MEDIUM if plan.locate_effort == "medium" else 1)
        loc *= 1 + EXTRA_VOTE_TIME * (plan.votes - 1)
        secs = max(eyes, loc) if plan.parallel else eyes + loc
        secs += second * LOCATE_S[plan.refine_tier] * side
    secs += OVERHEAD_S

    top1 = 0.72 if not plan.locate else 0.77
    top1 += {"fast": -0.04, "base": 0.0, "strong": 0.02}[plan.eyes_tier]
    top1 += {1024: -0.03, 1280: -0.01, 1568: 0.0}[plan.image_side]
    if plan.locate:
        top1 += {"fast": -0.08, "base": 0.0, "strong": 0.06}[plan.locate_tier]
        top1 += -0.01 if plan.parallel else 0.0          # no meta hint for the locator
        top1 += 0.02 if plan.locate_effort == "medium" else 0.0
        top1 += 0.025 * (plan.votes - 1)
        top1 += 0.06 * second              # a second look fixes some of the hard frames
    top1 = min(top1, 0.95)

    img = IMAGE_TOKENS[plan.image_side]
    new = img + TEXT_IN + EYES_OUT
    cached = eyes_system_tokens
    if plan.locate:
        new += plan.votes * (img + TEXT_IN + LOCATE_OUT) + second * (img + 3 * TEXT_IN + LOCATE_OUT)
        cached += (plan.votes + second) * LOCATE_SYSTEM_TOKENS
    return Estimate(secs=round(secs, 1), top1=round(top1, 2), tokens=int(new + cached),
                    new_tokens=int(new), source="rough")


# ---------------------------------------------------------------- calibration file

def signature(settings: Settings) -> str:
    """Which models a measurement belongs to (the base models of both stages)."""
    e, l = settings.eyes, settings.locate
    return f"{e.provider}:{e.model}/{e.effort or '-'} + {l.provider}:{l.model}/{l.effort or '-'}"


def load_calibration(data_dir: Path) -> list[dict]:
    p = data_dir / CALIBRATION_FILE
    if not p.is_file():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("points", [])
    except (ValueError, OSError):
        return []


def save_point(data_dir: Path, point: dict) -> None:
    points = [p for p in load_calibration(data_dir)
              if (p["signature"], p["level"], p["speed"], p["accuracy"])
              != (point["signature"], point["level"], point["speed"], point["accuracy"])]
    points.append(point)
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / CALIBRATION_FILE).write_text(json.dumps({"version": 1, "points": points}, indent=1),
                                             encoding="utf-8")


def make_point(settings: Settings, summary: dict) -> dict:
    return {"signature": signature(settings), "level": settings.level, "speed": settings.speed,
            "accuracy": settings.accuracy, "date": time.strftime("%Y-%m-%d"), **summary}


def catalog_tokens(settings: Settings) -> int:
    p = settings.data_dir / "features.json"
    try:
        return max(2000, int(p.stat().st_size / 6))  # measured: 171 KB of features.json ~ 28k tokens
    except OSError:
        return EYES_SYSTEM_TOKENS


def estimate(settings: Settings, level: str | None = None, speed: int | None = None,
             accuracy: int | None = None, points: list[dict] | None = None) -> Estimate:
    level = level or settings.level
    speed = speed or settings.speed
    accuracy = accuracy or settings.accuracy
    cat = catalog_tokens(settings)
    target = rough(make_plan(level, speed, accuracy), cat)
    if points is None:
        points = load_calibration(settings.data_dir)
    sig = signature(settings)
    mine = [p for p in points if p["signature"] == sig and p["level"] == level]
    if not mine:
        return target
    near = min(mine, key=lambda p: (abs(p["speed"] - speed) + abs(p["accuracy"] - accuracy),
                                    -p.get("n", 0)))
    exact = near["speed"] == speed and near["accuracy"] == accuracy
    base = rough(make_plan(level, near["speed"], near["accuracy"]), cat)

    def ratio(a: float, b: float) -> float:
        return a / b if b else 1.0

    km = near.get("km_median")
    if km is not None and not exact:
        km = km * ratio(1 - target.top1, 1 - base.top1)
    cost = near.get("cost_usd")
    if cost is not None and not exact:
        cost = cost * ratio(target.tokens, base.tokens)
    return Estimate(
        secs=round(near["secs_median"] * (1 if exact else ratio(target.secs, base.secs)), 1),
        top1=round(min(max(near["top1"] + (0 if exact else target.top1 - base.top1), 0.0), 1.0), 2),
        tokens=int(near["tokens"] * (1 if exact else ratio(target.tokens, base.tokens))),
        new_tokens=int(near["new_tokens"] * (1 if exact else ratio(target.new_tokens, base.new_tokens))),
        km=None if km is None else round(km),
        cost_usd=cost,
        source="measured" if exact else "calibrated",
    )


def grid(settings: Settings, level: str | None = None) -> dict[tuple[int, int], Estimate]:
    points = load_calibration(settings.data_dir)
    return {(s, a): estimate(settings, level, s, a, points) for s in SCALE for a in SCALE}


# ---------------------------------------------------------------- text

def tokens_text(n: int) -> str:
    return f"{n / 1000:.1f}k" if n < 10000 else f"{n / 1000:.0f}k"


def line(e: Estimate) -> str:
    parts = [f"~{e.secs:.1f} s", f"right country ~{e.top1:.0%}"]
    if e.km is not None:
        parts.append(f"median {e.km:.0f} km")
    parts.append(f"~{tokens_text(e.tokens)} tokens ({tokens_text(e.new_tokens)} new)")
    if e.cost_usd:
        parts.append(f"~${e.cost_usd:.3f}")
    return " | ".join(parts) + f"   [{e.source}]"


def as_dict(e: Estimate) -> dict:
    return asdict(e)
