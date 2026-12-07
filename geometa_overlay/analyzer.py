"""Analysis pipeline: screenshot -> country (metas) -> spot on the map -> one final answer.

Stage 1 "eyes":   a model fills a checklist of features from data/features.json (the meta
                  catalog, ~30k tokens), scoring.py turns it into country probabilities.
                  Only from accuracy 3; at accuracy 5 it runs twice (whole + zoomed).
Stage 2 "locate": a model puts the photo on the map (lat/lon + region + nearest town).
                  Always runs; 1-5 looks at once (whole photo, text, zoomed parts), merged.
Second looks:     on the slow side, closer passes re-check the answer, each with the last
                  answer as a hint.
Final:            the map spot has priority. The country shown is the country the main dot
                  lies in, so the country and the dot can never disagree.

Each stage runs on its own provider (Claude Code, Anthropic API, OpenAI-compatible...).
"""
from __future__ import annotations

import asyncio
import base64
import io
import time
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from . import country_map, scoring
from .countries import COUNTRIES, SCRIPTS
from .geo import haversine_km
from .providers import Usage, make_provider
from .settings import Settings

MAX_SIDE = 1568

CHECK_ORDER = [
    "Google Car", "Coverage", "Driving Direction", "Street Markings", "Bollards", "Chevrons",
    "Guardrails", "Poles", "Sign Posts", "Street Sign", "Street Name", "Milestone Markers",
    "License Plate", "Cars", "Language", "Buildings", "Flora", "Other",
]


def catalog_text(features: dict[str, dict]) -> str:
    by_cat: dict[str, list[dict]] = {}
    for f in features.values():
        by_cat.setdefault(f["category"], []).append(f)
    order = [c for c in CHECK_ORDER if c in by_cat] + [c for c in by_cat if c not in CHECK_ORDER]
    parts = []
    for cat in order:
        parts.append(f"## {cat}")
        parts += [f"- {f['id']}: {f['look_for']}" for f in by_cat[cat]]
    return "\n".join(parts)


# ---------------------------------------------------------------- stage 1: eyes

SCREEN_RULE = """The screenshot is a whole screen. Besides the street-level photo it may show browser tabs,
the address bar, the Google Maps interface (place card, minimap, buttons, the date and copyright
line), other windows or the taskbar. Ignore all of that, including any place names, addresses,
coordinates or links in it. Judge ONLY by what is inside the street-level photo itself."""

EYES_PROMPT = """You are the eyes of a GeoGuessr assistant. You get one Google Street View screenshot.
Your only job is to report what is VISIBLE, using the feature catalog below. A separate program
does the country scoring, so be precise and conservative.

{screen}

Look over the WHOLE photo before answering: the near road, both roadsides, and far away along
the road and around the horizon. Players often cannot move or zoom, so a pole or a bollard far
in the distance, a car corner at the bottom or a sign at the edge is exactly what matters.
Small, distant, partly hidden or blurry things count: list them with certainty "low" instead of
skipping them.

Procedure:
1. Set is_street_view=false (and leave everything else empty) ONLY if there is no real-world
   outdoor photo at all (desktop, text page, plain map without a photo, a game menu).
   Partial or zoomed-in street photos (a sign, a pole, a plate, a car) count as true.
2. Driving side: from cars, road signs facing, lane usage. "unknown" if not clear.
3. Scripts: every NON-Latin writing system visible on signs/shops (add "latin" if Latin text).
4. Sun: only if a compass is visible on the screen AND the sun or clear shadows show where the
   sun is: "north" or "south" (the side of the sky the sun is on). Otherwise "unknown".
5. Go through the catalog as a checklist, category by category, asking yourself each time:
   Google car - is a part of the car visible at the bottom (colour, roof rack, antenna, blur)?
   Road - surface, edge and centre lines, their colours and dashes?
   Bollards, chevrons, guardrails - near AND far along the road?
   Poles - utility and lamp poles, material, shape, markings, insulators, near AND far?
   Signs, street names, milestones, plates, cars - shapes, colours, fonts?
   Language, buildings, flora.
   List each feature id that you see. certainty="high" only if clearly visible and matching
   the description; "low" if small, far, partially visible or you are unsure. Do NOT list
   features that are not there at all. When two catalog entries look similar, pick only the
   one whose details match.
6. guess: your own best country from overall impression (landscape, soil, architecture,
   vegetation, road quality), or "unknown".

# Feature catalog
"""

EYES_PROMPT = EYES_PROMPT.replace("{screen}", SCREEN_RULE)

EYES_SCHEMA = {
    "type": "object",
    "properties": {
        "is_street_view": {"type": "boolean"},
        "driving_side": {"type": "string", "enum": ["left", "right", "unknown"]},
        "scripts": {"type": "array", "items": {"type": "string", "enum": ["latin", *SCRIPTS]}},
        "features": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    # no enum: 450 ids make the schema huge; unknown ids are ignored by scoring
                    "id": {"type": "string"},
                    "certainty": {"type": "string", "enum": ["high", "low"]},
                },
                "required": ["id", "certainty"],
                "additionalProperties": False,
            },
        },
        "sun": {"type": "string", "enum": ["north", "south", "unknown"]},
        "guess": {"type": "string", "enum": ["unknown", *COUNTRIES]},
    },
    "required": ["is_street_view", "driving_side", "scripts", "sun", "features", "guess"],
    "additionalProperties": False,
}

# ---------------------------------------------------------------- stage 2: locate

LOCATE_PROMPT = """You are a top GeoGuessr player. You get one street-level screenshot and sometimes a
hint: the countries a meta scan found most likely. The hint can be wrong between neighbours
(Germany/Austria, Czechia/Slovakia...): verify it. Put the photo on the map.
Your answer is FINAL: the country shown to the user is the country your main point lies in.

{screen}

Use, in order of strength:
1. Readable text inside the photo: town names and distances on signs, phone numbers / area codes, license plate
   region codes, road numbers and route shields, shop names, postal codes, landmarks.
2. Language/dialect, regional sign or bollard styles, road markings.
3. Terrain, climate, vegetation, soil colour, architecture, urban vs rural density.

is_street_view: false only if there is no real-world outdoor photo at all (desktop, text page,
plain map, game menu); then give no candidates.

checklist: before the answer, look over the WHOLE photo (near road, both roadsides, far away
along the road and at the horizon, the bottom edge for the Google car) and write what you see
for each item, a few words each: {checklist_keys}. Mention things even if they are small, far
or blurry ("far: wooden pole with a ladder"). Empty string if there is nothing. Use these in
your answer: metas like poles, bollards and road lines often decide between neighbours.

For each candidate:
- country: English name from the hint list if it is one of them, otherwise the usual English name.
- lat, lon: your best estimate of where the photo was taken, decimal degrees. The point MUST lie
  on land inside that country.
- place: short name of the spot: the nearest notable city/town and, if useful, its state/province,
  e.g. "Marikina, Metro Manila", "Medicine Hat, Alberta", "near Mangaratiba, Rio de Janeiro".
  Latin script exactly as Google Maps labels it.

Rules:
{answer_rule}
- Every string short.{pace}"""

ANSWER_RULES = {
    "full": """- Up to 3 candidates, clearly different places, best first. probability: calibrated, sums to <= 1.
- clues: max 2 things actually visible in the image, each with what it points to. English.""",
    "brief": """- Exactly 1 candidate: your best spot. probability: how sure you are, 0..1.
- clues: at most 1, the strongest thing visible in the image. English.""",
}

LOCATE_SCHEMA = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "country": {"type": "string"},
                    "lat": {"type": "number"},
                    "lon": {"type": "number"},
                    "place": {"type": "string"},
                    "probability": {"type": "number"},
                },
                "required": ["country", "lat", "lon", "place", "probability"],
                "additionalProperties": False,
            },
        },
        "clues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"clue": {"type": "string"}, "points_to": {"type": "string"}},
                "required": ["clue", "points_to"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["is_street_view", "candidates", "clues"],
    "additionalProperties": False,
}
CHECKLIST = {
    "google_car": "Google car",
    "road": "road and lines",
    "bollards": "bollards",
    "poles": "poles",
    "signs_plates": "signs and plates",
    "language": "language",
    "sun_shadows": "sun and shadows",
    "landscape": "landscape",
}
LOCATE_SCHEMA["properties"] = {
    "is_street_view": {"type": "boolean"},
    "checklist": {"type": "object", "properties": {k: {"type": "string"} for k in CHECKLIST},
                  "required": list(CHECKLIST), "additionalProperties": False},
    **LOCATE_SCHEMA["properties"],
}
LOCATE_SCHEMA["required"] = ["is_street_view", "checklist", *LOCATE_SCHEMA["required"][1:]]
LOCATE_PROMPT = LOCATE_PROMPT.replace("{checklist_keys}", ", ".join(CHECKLIST))


# Each look sees the photo a little differently, so the answers do not just repeat each other.
LOOKS = {
    "full": ("full", ""),
    "text": ("full", "\nLook first at readable text: signs, plates, road numbers, shop names, phone codes."),
    "center": ("center", "\nThis is the centre of the screenshot, enlarged. Look closely at small details."),
    "left": ("left", "\nThis is the left part of the screenshot, enlarged. Look closely at small details."),
    "right": ("right", "\nThis is the right part of the screenshot, enlarged. Look closely at small details."),
    "far": ("far", "\nThis is the far distance around the horizon, strongly enlarged: poles, bollards, signs and "
                   "road lines far away. Look closely, even at blurry things."),
}
# what the catalog pass is told about each part
EYES_VIEW_TEXT = {
    "full": "Analyze this screenshot.",
    "center": "This is the centre of the screenshot, enlarged. Analyze it, small details included.",
    "far": "This is the far distance around the horizon, strongly enlarged. Analyze it: distant poles, "
           "bollards, signs and road lines count, even blurry ones.",
    "left": "This is the left part of the screenshot, enlarged. Analyze it, small details included.",
    "right": "This is the right part of the screenshot, enlarged. Analyze it, small details included.",
}
# several parts in one request (meta only): the catalog is sent once for all of them
EYES_PART = {
    "full": "the whole screenshot",
    "center": "its centre, enlarged",
    "far": "the far distance around the horizon, strongly enlarged (distant poles, bollards, signs, lines)",
    "left": "its left part, enlarged",
    "right": "its right part, enlarged",
}
EYES_TOGETHER_TEXT = """These {n} images are ONE screenshot: the whole of it and enlarged parts of it.
{parts}
Analyze them together as one scene and give ONE answer. A feature seen in any image counts,
even a small, far or blurry one (certainty "low")."""
VOTE_RADIUS_KM = 150     # answers closer than this, in the same country, count as one spot

REFINE_PROMPT = """
A first quick pass answered (it may be wrong):
{first}
Take a second, closer look. Read every sign, plate and road number you can; check what separates
these places from their neighbours. Keep the first answer only if the image supports it,
otherwise correct it."""


def zoom_center(img: Image.Image, keep: float = 0.6) -> Image.Image:
    """The middle part of the screenshot, where the road and the details usually are."""
    w, h = img.size
    cw, ch = int(w * keep), int(h * keep)
    left, top = (w - cw) // 2, (h - ch) // 2
    return img.crop((left, top, left + cw, top + ch))


def crop_view(img: Image.Image, view: str) -> Image.Image:
    """full | center | far | left | right (the halves keep 60% of the width, the middle 80% of the height;
    far = the middle 35% around the horizon, where distant poles and bollards are)."""
    if view == "center":
        return zoom_center(img)
    if view == "far":
        return zoom_center(img, 0.35)
    if view in ("left", "right"):
        w, h = img.size
        cw = int(w * 0.6)
        x = 0 if view == "left" else w - cw
        return img.crop((x, int(h * 0.1), x + cw, int(h * 0.9)))
    return img


def merge_seen(seen: list[dict]) -> dict:
    """Several checklist passes -> one: every feature seen anywhere, the surest certainty wins."""
    if len(seen) == 1:
        return seen[0]
    out = dict(seen[0])
    out["is_street_view"] = any(s.get("is_street_view") for s in seen)
    out["driving_side"] = next((s["driving_side"] for s in seen if s.get("driving_side") not in (None, "unknown")),
                               "unknown")
    out["scripts"] = sorted({x for s in seen for x in s.get("scripts", [])})
    feats: dict[str, str] = {}
    for s in seen:
        for f in s.get("features", []):
            if feats.get(f["id"]) != "high":
                feats[f["id"]] = f["certainty"]
    out["features"] = [{"id": k, "certainty": v} for k, v in feats.items()]
    out["guess"] = next((s["guess"] for s in seen if s.get("guess") not in (None, "unknown")), "unknown")
    out["sun"] = next((s["sun"] for s in seen if s.get("sun") not in (None, "unknown")), "unknown")
    return out


def merge_checklists(answers: list[dict]) -> dict:
    """Every item from the first answer that saw something; the main (whole photo) answer first."""
    out = {}
    for k in CHECKLIST:
        out[k] = next((a["checklist"][k] for a in answers if (a.get("checklist") or {}).get(k)), "")
    return out


def refine_text(hint: str | None, first: "Final") -> str:
    lines = [f"- {c['country']}: {c['place']} ({c['lat']:.2f}, {c['lon']:.2f}) {c['probability']:.0%}"
             for c in first.places] or [f"- {first.country} (no map spot)"]
    return (hint or "Where exactly was this taken?") + REFINE_PROMPT.format(first="\n".join(lines))


def merge_votes(answers: list[dict], radius_km: float) -> dict:
    """Several locate answers -> one. Nearby candidates in the same country add up."""
    n = len(answers)
    points = []
    for a in answers:
        for c in a.get("candidates", []):
            c = dict(c)
            c["country"] = country_map.country_at(c["lat"], c["lon"]) or c["country"]
            c["probability"] = float(c.get("probability") or 0) / n
            points.append(c)
    points.sort(key=lambda c: -c["probability"])
    clusters: list[dict] = []
    for c in points:
        for cl in clusters:
            if cl["country"] == c["country"] and haversine_km(cl["lat"], cl["lon"], c["lat"], c["lon"]) <= radius_km:
                cl["probability"] += c["probability"]  # the strongest member keeps its spot and name
                cl["votes"] += 1
                break
        else:
            clusters.append({**c, "votes": 1})
    clusters.sort(key=lambda c: -c["probability"])
    return {"is_street_view": any(a.get("is_street_view", True) for a in answers),
            "checklist": merge_checklists(answers),
            "candidates": clusters[:3], "clues": next((a["clues"] for a in answers if a.get("clues")), [])}


def locate_prompt(brief: bool = False, think: bool = False) -> str:
    """think: the model may deliberate (higher effort); otherwise it is told to be fast."""
    return (LOCATE_PROMPT.replace("{answer_rule}", ANSWER_RULES["brief" if brief else "full"])
            .replace("{pace}", "" if think else " Be fast: no long deliberation.")
            .replace("{screen}", SCREEN_RULE))


def encode_image(img: Image.Image | str | Path, side: int = MAX_SIDE) -> str:
    if not isinstance(img, Image.Image):
        img = Image.open(img)
    img = img.convert("RGB")
    img.thumbnail((side, side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return base64.b64encode(buf.getvalue()).decode()


# ---------------------------------------------------------------- final answer

@dataclass
class Final:
    country: str
    confidence: float
    places: list[dict]                       # map candidates, country fixed by the dot position
    clues: list[dict]                        # location clues
    metas: list[scoring.Evidence]            # metas that support the final country
    others: list[tuple[str, float]]          # other countries from the meta scan
    seen: dict
    corrected_from: str | None = None        # meta scan said X, the map spot says otherwise
    secs: float = 0.0
    locate_error: str | None = None
    checklist: dict = field(default_factory=dict)   # what the map-spot model saw, item by item
    meta_only: bool = False
    usage: Usage = field(default_factory=Usage)
    extra: dict = field(default_factory=dict)

    @property
    def points(self) -> list[dict]:
        """Candidates that lie in the final country — these are drawn on its map."""
        return [c for c in self.places if c["country"] == self.country]


NOTHING = {"", "none", "not visible", "none visible", "no", "n/a", "-", "nothing", "not seen"}


def _nothing(text: str) -> bool:
    return (text or "").strip().strip(".").lower() in NOTHING


def finalize(seen: dict, verdict: scoring.Verdict | None, loc: dict | None, error: str | None = None) -> Final:
    """Merges both stages. The map spot has priority over the meta scan."""
    places = []
    for c in (loc or {}).get("candidates", []):
        c = dict(c)
        # the country is defined by where the dot actually is, not by what the model wrote
        c["country"] = country_map.country_at(c["lat"], c["lon"]) or c["country"]
        places.append(c)
    places.sort(key=lambda c: -c["probability"])
    places = places[:3]

    verdict = verdict or scoring.Verdict(top=[])      # no catalog: the map spot is all there is
    probs = dict(verdict.top)
    if places:
        country = places[0]["country"]
        conf = sum(c["probability"] for c in places if c["country"] == country)
        conf = min(max(conf, probs.get(country, 0.0)), 1.0)
    elif verdict.top:
        country, conf = verdict.country, verdict.confidence
    else:
        country, conf = "unknown", 0.0

    return Final(
        country=country,
        confidence=conf,
        places=places,
        clues=(loc or {}).get("clues", [])[:2],
        metas=[e for e in verdict.evidence if e.points > 0 and (not e.countries or country in e.countries)],
        others=[(c, p) for c, p in verdict.top if c != country][:3],
        seen=seen,
        corrected_from=verdict.country if verdict.top and country != verdict.country else None,
        locate_error=error,
        checklist={k: v for k, v in ((loc or {}).get("checklist") or {}).items() if not _nothing(v)},
    )


class Analyzer:
    """Runs one screenshot through the stages the plan (speed + accuracy sliders) asks for."""

    def __init__(self, settings: Settings, features: dict[str, dict] | None = None):
        self.settings = settings
        self.plan = plan = settings.plan
        country_map.configure(settings.data_dir)
        self.features = {}
        if plan.eyes:
            self.features = features if features is not None else scoring.load_features(
                settings.data_dir / "features.json")
        cache = settings.cache_dir

        def provider(stage: str, tier: str, system: str, schema: dict, effort: str | None = None):
            st = settings.stage_for(stage, tier, effort)
            return make_provider(st, settings.provider(st.provider), system, schema, cache)

        # one provider per pass: each keeps its own warm connection, so passes really run at once
        eyes_system = EYES_PROMPT + catalog_text(self.features) if plan.eyes else ""
        # eyes_together: all parts as images of ONE request, so the ~30k-token catalog goes once
        n_eyes = 1 if plan.eyes and plan.eyes_together else len(plan.eyes_looks)
        self.eyes = [provider("eyes", plan.eyes_tier, eyes_system, EYES_SCHEMA) for _ in range(n_eyes)]
        think = plan.effort != "low"
        system = locate_prompt(plan.brief, think)
        self.locators = [provider("locate", plan.tier, system, LOCATE_SCHEMA, plan.effort) for _ in plan.looks]
        self.refiner = None
        if plan.second_looks:
            self.refiner = provider("locate", plan.tier, locate_prompt(False, think), LOCATE_SCHEMA, plan.effort)

    @property
    def locator(self):
        return self.locators[0] if self.locators else None

    @property
    def label(self) -> str:
        s = self.settings
        parts = []
        if self.eyes:
            parts.append(self.eyes[0].label + (f" x{len(self.eyes)}" if len(self.eyes) > 1 else ""))
        if self.locator:
            parts.append(self.locator.label + (f" x{len(self.locators)}" if len(self.locators) > 1 else ""))
        stages = " + ".join(parts) + (f" (+ {self.refiner.label})" if self.refiner else "")
        if self.plan.meta_only:
            return f"meta only [{stages}]"
        return f"speed={s.speed} accuracy={s.accuracy} effort={self.plan.effort} [{stages}]"

    def _providers(self):
        return [p for p in [*self.eyes, *self.locators, self.refiner] if p is not None]

    def prewarm(self) -> None:
        """Starts provider processes / connections in advance so the hotkey does not wait."""
        for p in self._providers():
            p.prewarm()

    def _image(self, img: Image.Image, view: str, cache: dict) -> str:
        if view not in cache:
            cache[view] = encode_image(crop_view(img, view), self.plan.image_side)
        return cache[view]

    async def _eyes(self, img: Image.Image, images: dict) -> tuple[dict, Usage]:
        """All checklist passes at once, merged into one (or one pass over all parts together)."""
        if self.plan.eyes_together:
            views = self.plan.eyes_looks
            parts = "\n".join(f"Image {i}: {EYES_PART[v]}" for i, v in enumerate(views, 1))
            return await self.eyes[0].ask([self._image(img, v, images) for v in views],
                                          EYES_TOGETHER_TEXT.format(n=len(views), parts=parts))
        results = await asyncio.gather(*(e.ask(self._image(img, view, images), EYES_VIEW_TEXT[view])
                                         for e, view in zip(self.eyes, self.plan.eyes_looks)),
                                       return_exceptions=True)
        answers = [r for r in results if not isinstance(r, BaseException)]
        if not answers:
            raise results[0]
        return merge_seen([a for a, _ in answers]), sum((u for _, u in answers), Usage())

    async def analyze(self, img) -> tuple[dict, scoring.Verdict | None, float]:
        """Stage 1 only (country from metas)."""
        if not isinstance(img, Image.Image):
            img = Image.open(img)
        t = time.perf_counter()
        seen, _ = await self._eyes(img.convert("RGB"), {})
        elapsed = time.perf_counter() - t
        if not seen.get("is_street_view"):
            return seen, None, elapsed
        return seen, scoring.score(seen, self.features, use_guess=not self.plan.meta_only), elapsed

    def locate_hint(self, verdict: scoring.Verdict) -> str:
        top = [(c, p) for c, p in verdict.top[:3] if p >= 0.05] or verdict.top[:1]
        metas = "; ".join(e.text for e in verdict.evidence if e.points > 0)[:600]
        return ("Hint — likely countries: " + ", ".join(f"{c} ({p:.0%})" for c, p in top)
                + (f"\nMetas found: {metas}" if metas else "")
                + "\nWhere exactly was this taken?")

    async def _locate(self, img: Image.Image, hint: str | None, images: dict) -> tuple[dict, Usage]:
        """All looks at once, merged into one answer."""
        def call(locator, look: str):
            view, focus = LOOKS[look]
            return locator.ask(self._image(img, view, images), (hint or "Where exactly was this taken?") + focus)

        results = await asyncio.gather(*(call(l, look) for l, look in zip(self.locators, self.plan.looks)),
                                       return_exceptions=True)
        answers = [r for r in results if not isinstance(r, BaseException)]
        if not answers:
            raise results[0]
        usage = sum((u for _, u in answers), Usage())
        if len(answers) == 1:
            return answers[0][0], usage
        return merge_votes([a for a, _ in answers], VOTE_RADIUS_KM), usage

    async def run(self, img) -> Final | None:
        """Full pipeline -> one final answer, or None if there is no Street View on the screen."""
        if not isinstance(img, Image.Image):
            img = Image.open(img)
        img = img.convert("RGB")
        plan = self.plan
        t = time.perf_counter()
        images: dict[str, str] = {}

        async def timed(coro):
            r = await coro
            return r, time.perf_counter() - t

        seen, verdict, loc, err = {}, None, None, None
        usage = Usage()
        extra: dict = {}
        if not plan.eyes:
            loc, usage = await self._locate(img, None, images)   # nothing else to show if it fails
            extra["locate_s"] = time.perf_counter() - t
            if not loc.get("is_street_view", True):
                return None
        elif not self.locators:  # meta only: the catalog passes are the answer
            seen, usage = await self._eyes(img, images)
            extra["eyes_s"] = time.perf_counter() - t
            if not seen.get("is_street_view"):
                return None
            verdict = scoring.score(seen, self.features, use_guess=False)
        elif plan.parallel:
            eyes_task = asyncio.create_task(timed(self._eyes(img, images)))
            loc_task = asyncio.create_task(timed(self._locate(img, None, images)))
            (seen, usage), extra["eyes_s"] = await eyes_task
            if not seen.get("is_street_view"):
                loc_task.cancel()
                return None
            verdict = scoring.score(seen, self.features)
            try:
                (loc, u), extra["locate_s"] = await loc_task
                usage = usage + u
            except Exception as e:
                extra["locate_s"], err = time.perf_counter() - t, str(e)
        else:
            seen, usage = await self._eyes(img, images)
            extra["eyes_s"] = time.perf_counter() - t
            if not seen.get("is_street_view"):
                return None
            verdict = scoring.score(seen, self.features)
            try:
                loc, u = await self._locate(img, self.locate_hint(verdict), images)
                usage = usage + u
            except Exception as e:  # no map spot — still show the country from metas
                err = str(e)
            extra["locate_s"] = time.perf_counter() - t - extra["eyes_s"]

        final = finalize(seen, verdict, loc, err)
        final.meta_only = plan.meta_only
        if verdict is not None:
            extra["meta_country"] = verdict.country

        t_ref = time.perf_counter()
        hint = self.locate_hint(verdict) if verdict is not None else None
        for _ in range(plan.second_looks):
            try:
                loc2, u = await self.refiner.ask(self._image(img, "full", images), refine_text(hint, final))
                usage = usage + u
                checked = final.checklist
                final = finalize(seen, verdict, loc2)
                final.checklist = {**checked, **final.checklist}   # keep what only the first look saw
                extra["refined"] = extra.get("refined", 0) + 1
            except Exception as e:  # keep the answer so far
                extra["refine_error"] = str(e)
                break
        if plan.second_looks:
            extra["refine_s"] = time.perf_counter() - t_ref

        final.secs = time.perf_counter() - t
        final.usage = usage
        final.extra = extra
        return final

    async def close(self) -> None:
        for p in self._providers():
            await p.close()


def place_line(c: dict, home_country: str | None = None) -> str:
    """'Marikina, Metro Manila'; the country is added if it is not the main one."""
    return c["place"] if c["country"] == home_country else f"{c['country']}: {c['place']}"


def usage_line(u: Usage) -> str:
    cost = f", ~${u.cost_usd:.4f}" if u.cost_usd else ""
    cache = f" ({u.cache_read_tokens} cached)" if u.cache_read_tokens else ""
    return f"{u.total_input} in{cache} / {u.output_tokens} out tokens{cost}"


def print_final(f: Final | None) -> None:
    if f is None:
        print("  no Street View")
        return
    fix = f"   (metas said {f.corrected_from})" if f.corrected_from else ""
    print(f"  => {f.country} {f.confidence:.0%}   ({f.secs:.1f} s, {usage_line(f.usage)}){fix}")
    for c in f.places:
        print(f"     {c['probability']:.0%}  {place_line(c, f.country)}  ({c['lat']:.2f}, {c['lon']:.2f})")
    for c in f.clues:
        print(f"     - {c['clue']} -> {c['points_to']}")
    for e in f.metas[:4]:
        print(f"     +{e.points:<4} {e.text[:90]}")
    for k, v in f.checklist.items():
        print(f"     seen {CHECKLIST.get(k, k)}: {v[:90]}")
    if f.locate_error:
        print(f"     ! locate failed: {f.locate_error}")
