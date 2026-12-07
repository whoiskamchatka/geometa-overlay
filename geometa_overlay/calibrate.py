"""`geometa calibrate`: measures time, accuracy and tokens at several slider positions with
your own models and screenshots, so the estimates next to the sliders are real numbers.

Every position runs every eval image once, so a calibration costs
(positions x images x 2-4) model calls. Start small: --metas 10 and the default positions.
"""
from __future__ import annotations

import asyncio
import dataclasses
from pathlib import Path

from . import estimate
from .evaluate import collect, run_eval
from .plan import make_plan
from .settings import LEVELS, Settings, SettingsError

DEFAULT_POSITIONS = "1:1,3:3,5:5,1:5,5:1"


def parse_positions(text: str) -> list[tuple[int, int]]:
    """'1:1,3:3' -> [(speed, accuracy), ...]"""
    out = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            s, a = (int(x) for x in part.split(":"))
        except ValueError:
            raise SettingsError(f"positions look like speed:accuracy, e.g. 3:3; got {part!r}") from None
        if not (1 <= s <= 5 and 1 <= a <= 5):
            raise SettingsError(f"speed and accuracy are 1..5; got {part!r}")
        out.append((s, a))
    return out


async def calibrate(settings: Settings, eval_dir: Path, n_metas: int, seed: int,
                    positions: list[tuple[int, int]], levels: list[str]) -> None:
    items = collect(settings, eval_dir, n_metas, seed)
    if not items:
        print(f"No images: put screenshots into {eval_dir}/<Country>/ or pass --metas N")
        return
    print(f"Calibrating {estimate.signature(settings)}")
    print(f"{len(levels)} level(s) x {len(positions)} position(s) x {len(items)} images")
    for level in levels:
        for speed, accuracy in positions:
            s = dataclasses.replace(settings, level=level, speed=speed, accuracy=accuracy)
            print(f"\n=== level={level} speed={speed} accuracy={accuracy}: {make_plan(level, speed, accuracy).summary}")
            summary = await run_eval(s, eval_dir, items=items)
            if summary:
                estimate.save_point(s.data_dir, estimate.make_point(s, summary))
    print(f"\nsaved -> {settings.data_dir / estimate.CALIBRATION_FILE}  (see `geometa estimate`)")


def run(settings: Settings, eval_dir: Path, n_metas: int, seed: int, positions: str, levels: str) -> None:
    lv = [x.strip() for x in levels.split(",") if x.strip()] if levels else [settings.level]
    bad = [x for x in lv if x not in LEVELS]
    if bad:
        raise SettingsError(f"unknown level(s): {', '.join(bad)}; use {', '.join(LEVELS)}")
    asyncio.run(calibrate(settings, eval_dir, n_metas, seed, parse_positions(positions), lv))
