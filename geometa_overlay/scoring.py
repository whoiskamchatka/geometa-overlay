"""The brain: turns what the AI saw into country probabilities, deterministically.

Logic:
  1. Hard filters (driving side, non-Latin script) — a big penalty for every country that
     does not match (not zero, so one AI mistake does not kill the answer). The sun (only read
     with a visible compass) gives a smaller penalty to the other hemisphere.
  2. Every detected feature adds points to its countries:
        weight = reliability * certainty * log(N / number_of_countries_with_this_feature)
     A feature unique to one country weighs a lot, one shared by 6 countries — little.
  3. The AI's own overall guess — a small bonus (left out in the "meta only" mode).
  4. softmax -> percentages.
"""
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from .countries import COUNTRIES, LEFT_DRIVING, NORTHERN, SCRIPTS, SOUTHERN

RELIABILITY = {"strong": 1.0, "medium": 0.6, "weak": 0.3}
CERTAINTY = {"high": 1.0, "low": 0.5}
DRIVING_PENALTY = 4.0
SCRIPT_PENALTY = 5.0
HEMISPHERE_PENALTY = 2.0   # weaker: the tropics see the sun on both sides over a year
GUESS_BONUS = 2.5
# How much to stretch the scores before softmax. Higher -> more confident percentages.
# Without it ~100 countries with no evidence eat the probability and the right answer shows as 4%.
# Tune it with eval.py on real screenshots.
SCALE = 1.5



def load_features(path: Path) -> dict[str, dict]:
    """data/features.json -> {feature id: feature}. Built by `geometa build-features`."""
    if not path.is_file():
        raise FileNotFoundError(
            f"{path} not found. Download the metas and build the catalog first:\n"
            "    geometa scrape --source geometas\n"
            "    geometa build-features")
    return {f["id"]: f for f in json.loads(path.read_text(encoding="utf-8"))["features"]}


@dataclass
class Evidence:
    text: str
    countries: list[str]
    points: float


@dataclass
class Verdict:
    top: list[tuple[str, float]]          # [(country, probability 0..1)] top 5
    evidence: list[Evidence] = field(default_factory=list)

    @property
    def country(self) -> str:
        return self.top[0][0]

    @property
    def confidence(self) -> float:
        return self.top[0][1]


def score(seen: dict, features: dict[str, dict], use_guess: bool = True) -> Verdict:
    """seen — JSON from the eyes stage (see analyzer.SCHEMA); features — load_features().

    use_guess=False: only metas count, not the AI's overall impression."""
    s = {c: 0.0 for c in COUNTRIES}
    ev: list[Evidence] = []
    n = len(COUNTRIES)

    side = seen.get("driving_side", "unknown")
    if side in ("left", "right"):
        ok = LEFT_DRIVING if side == "left" else set(COUNTRIES) - LEFT_DRIVING
        for c in COUNTRIES:
            if c not in ok:
                s[c] -= DRIVING_PENALTY
        ev.append(Evidence(f"{side}-hand traffic", [], 0))

    for script in seen.get("scripts", []):
        if script not in SCRIPTS:
            continue
        ok = SCRIPTS[script]
        for c in COUNTRIES:
            if c not in ok:
                s[c] -= SCRIPT_PENALTY
        ev.append(Evidence(f"script: {script}", sorted(ok), 0))

    # the sun is in the north when seen from the southern hemisphere, and the other way round
    hemisphere = {"north": "southern", "south": "northern"}.get(seen.get("sun", "unknown"))
    if hemisphere:
        wrong = NORTHERN if hemisphere == "southern" else SOUTHERN
        for c in wrong:
            s[c] -= HEMISPHERE_PENALTY
        ev.append(Evidence(f"sun to the {seen['sun']}: {hemisphere} hemisphere", [], 0))

    for hit in seen.get("features", []):
        f = features.get(hit.get("id"))
        if not f:
            continue
        k = len(f["countries"])
        pts = RELIABILITY[f["reliability"]] * CERTAINTY.get(hit.get("certainty"), 0.5) * math.log(n / k)
        for c in f["countries"]:
            s[c] += pts
        ev.append(Evidence(f["look_for"], f["countries"], round(pts, 2)))

    guess = seen.get("guess") if use_guess else None
    if guess in s:
        s[guess] += GUESS_BONUS
        ev.append(Evidence("overall look of the scene (AI impression)", [guess], GUESS_BONUS))

    mx = max(s.values())
    exp = {c: math.exp(SCALE * (v - mx)) for c, v in s.items()}
    total = sum(exp.values())
    top = sorted(((c, e / total) for c, e in exp.items()), key=lambda x: -x[1])[:5]
    ev.sort(key=lambda e: -e.points)
    return Verdict(top=top, evidence=ev)
