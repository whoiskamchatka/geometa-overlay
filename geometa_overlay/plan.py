"""Speed and accuracy sliders (or "meta only") -> what the analyzer does for one screenshot.

Two modes:

  normal     the AI may use everything it knows: country, region, nearest town, a dot on the
             map. The sliders decide how much work goes into it.
  meta only  the answer comes only from the meta catalog (data/features.json): country and the
             metas behind it, no region, town or dot. The sliders do not apply: the photo is
             always inspected in detail, zoomed parts included.

The metas are inspected in both modes. Every map-spot answer starts with a checklist (Google
car, road and lines, bollards, poles, signs and plates, language, sun and shadows, landscape)
that has to mention even small, far or blurry things. The higher the accuracy, the closer it
looks: zoomed parts of the screenshot ("center", "far" = the distance around the horizon,
"left", "right") get their own passes.

  accuracy = how much work and which model: tokens grow fast with it
    1  small model, one look at a small picture, quick checklist             ~4k tokens
    2  main model, whole photo + the zoomed centre                           ~10k
    3  main model, the meta catalog + whole photo + zoomed centre            ~45k
    4  main model, the catalog on whole + centre + far, four looks           ~110k
    5  strong model, the catalog on five parts, six looks                    ~190k

  speed = how many rounds one after another and how long the model may think: time grows
    5  one round, everything at the same time                                      ~2.5 s
    4  two rounds: the catalog first, its hint goes to the map spot                 ~3.5 s
    3  three rounds: + a second, closer look at the answer                          ~8 s
    2  three rounds, the model thinks hard                                          ~13 s
    1  four rounds (two second looks), thinks hard                                  ~20 s
  Measured with Claude Code; a lighter thinking setting made no difference there, so the
  steps are rounds, and "thinks hard" only on the slow end.
  Without the catalog (accuracy 1-2) the rounds after the first are second looks.

Through Claude Code a round costs about the same time with any model, so the model sits on
the accuracy slider and the speed slider decides how many rounds and how much thinking.
The catalog is ~30k tokens on its own, so it only comes in from accuracy 3. Looks run at the
same time, so more looks cost tokens much more than time. Tokens are not a slider: they are
the price of the combination, shown next to it (see estimate.py).
"""
from __future__ import annotations

from dataclasses import dataclass

SCALE = (1, 2, 3, 4, 5)
SPEED_NAMES = {1: "slowest", 2: "slow", 3: "normal", 4: "fast", 5: "fastest"}
ACCURACY_NAMES = {1: "rough", 2: "light", 3: "normal", 4: "careful", 5: "maximum"}
LEGACY_SPEED = {"eco": 2, "balanced": 3, "fast": 4, "max": 5}
TIERS = ("fast", "base", "strong")

# accuracy -> (model tier, catalog passes, map-spot looks, image side px)
#   views: "full" whole screenshot, "text" whole one reading text first, "center" zoomed
#          centre, "far" strongly zoomed distance around the horizon, "left" / "right" halves
ACCURACY = {
    1: ("fast", (), ("full",), 768),
    2: ("base", (), ("full", "center"), 1568),
    3: ("base", ("full",), ("full", "center"), 1568),
    4: ("base", ("full", "center", "far"), ("full", "text", "center", "far"), 1568),
    5: ("strong", ("full", "center", "far", "left", "right"),
        ("full", "text", "center", "far", "left", "right"), 1568),
}

# meta only: every part of the screenshot as an image of ONE catalog request (the ~30k-token
# catalog is sent once, not once per part: ~40k tokens instead of ~150k)
META_ONLY_VIEWS = ("full", "center", "far", "left", "right")

# speed -> (rounds one after another, how much the map-spot model thinks)
SPEED = {
    5: (1, "low"),
    4: (2, "low"),
    3: (3, "low"),
    2: (3, "high"),
    1: (4, "high"),
}

MODEL_TEXT = {"fast": "small model", "base": "main model", "strong": "strong model"}
EFFORT_TEXT = {"low": "", "medium": ", thinks a little", "high": ", thinks hard"}


@dataclass(frozen=True)
class Plan:
    speed: int
    accuracy: int
    eyes_looks: tuple[str, ...]  # catalog checklist passes; () = no catalog at all
    looks: tuple[str, ...]       # map-spot answers at the same time, merged into one; () = none
    image_side: int              # longest side of the image sent to the models, px
    tier: str                    # model tier for the map spot (and the second look)
    effort: str                  # how long the map-spot model may think
    parallel: bool               # one round: catalog and spot at the same time (no hint for the spot)
    brief: bool                  # one spot and one clue per answer
    second_looks: int            # closer looks after the first answer, each with the last answer as a hint
    meta_only: bool = False      # the answer comes only from the meta catalog
    eyes_together: bool = False  # all catalog parts as images of one request: the catalog is sent once

    # the checklist is pattern matching on a 30k-token catalog: the small model is slow and
    # sloppy with it and the strong one is not worth its time, so it is always the main model
    eyes_tier = "base"

    @property
    def eyes(self) -> bool:
        return bool(self.eyes_looks)

    @property
    def votes(self) -> int:
        return len(self.looks)

    @property
    def summary(self) -> str:
        if self.meta_only:
            return (f"meta only: one catalog pass over {len(self.eyes_looks)} parts of the screenshot "
                    f"({', '.join(self.eyes_looks)}) together; country and metas, no AI guess, no dot")
        parts = [MODEL_TEXT[self.tier] + EFFORT_TEXT[self.effort]]
        parts.append(f"meta catalog on {', '.join(self.eyes_looks)}" if self.eyes else "quick meta checklist")
        n = self.votes
        parts.append(f"{n} look{'s' if n > 1 else ''} at the photo"
                     + (f" ({', '.join(self.looks)})" if n > 1 else ""))
        parts.append(f"image {self.image_side}px")
        if self.eyes:
            parts.append("all at once" if self.parallel else "catalog first, then the spot")
        if self.brief:
            parts.append("one spot")
        if self.second_looks:
            parts.append("then a second look" if self.second_looks == 1 else f"then {self.second_looks} more looks")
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


def make_plan(speed: int, accuracy: int, meta_only: bool = False) -> Plan:
    if meta_only:  # the sliders do not apply
        return Plan(speed=speed, accuracy=accuracy, eyes_looks=META_ONLY_VIEWS, looks=(), image_side=1568,
                    tier="base", effort="low", parallel=True, brief=False, second_looks=0, meta_only=True,
                    eyes_together=True)
    tier, eyes_looks, looks, side = ACCURACY[accuracy]
    rounds, effort = SPEED[speed]
    # round 1: the catalog (or, without it, the map spot); round 2: the map spot with the
    # catalog's hint; every round after that is a closer second look at the last answer
    parallel = rounds == 1
    second = rounds - (2 if eyes_looks else 1)
    return Plan(speed=speed, accuracy=accuracy, eyes_looks=eyes_looks, looks=looks, image_side=side,
                tier=tier, effort=effort, parallel=parallel, brief=accuracy == 1,
                second_looks=max(second, 0))
