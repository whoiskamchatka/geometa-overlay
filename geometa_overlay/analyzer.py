"""Analysis pipeline: screenshot -> country (metas) -> spot on the map -> one final answer.

Stage 1 "eyes":   a model fills a checklist of features from data/features.json,
                  scoring.py turns it into country probabilities.
Stage 2 "locate": a model puts the photo on the map (lat/lon + place name). Skipped on the
                  "country" level.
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

EYES_PROMPT = """You are the eyes of a GeoGuessr assistant. You get one Google Street View screenshot.
Your only job is to report what is VISIBLE, using the feature catalog below. A separate program
does the country scoring, so be precise and conservative.

Procedure:
1. Set is_street_view=false (and leave everything else empty) ONLY if there is no real-world
   outdoor photo at all (desktop, text page, plain map without a photo, a game menu).
   Partial or zoomed-in street photos (a sign, a pole, a plate, a car) count as true.
2. Driving side: from cars, road signs facing, lane usage. "unknown" if not clear.
3. Scripts: every NON-Latin writing system visible on signs/shops (add "latin" if Latin text).
4. Go through the catalog in order (Google car, road markings, bollards, chevrons, guardrails,
   poles, signs, plates, cars, language, buildings, flora) and list each feature id that you
   actually see. certainty="high" only if clearly visible and matching the description;
   "low" if partially visible or you are unsure. Do NOT list features you are guessing.
   When two catalog entries look similar, pick only the one whose details match.
5. guess: your own best country from overall impression (landscape, soil, architecture,
   vegetation, road quality), or "unknown".

# Feature catalog
"""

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
        "guess": {"type": "string", "enum": ["unknown", *COUNTRIES]},
    },
    "required": ["is_street_view", "driving_side", "scripts", "features", "guess"],
    "additionalProperties": False,
}

# ---------------------------------------------------------------- stage 2: locate

LOCATE_PROMPT = """You are a top GeoGuessr player. You get one street-level screenshot and a hint:
the countries a fast meta scan found most likely. The hint can be wrong between neighbours
(Germany/Austria, Czechia/Slovakia...). Verify it, then put the photo on the map.
Your answer is FINAL: the country shown to the user is the country your main point lies in.

Use, in order of strength:
1. Readable text: town names and distances on signs, phone numbers / area codes, license plate
   region codes, road numbers and route shields, shop names, postal codes, landmarks.
2. Language/dialect, regional sign or bollard styles, road markings.
3. Terrain, climate, vegetation, soil colour, architecture, urban vs rural density.

For each candidate:
- country: English name from the hint list if it is one of them, otherwise the usual English name.
- lat, lon: your best estimate of where the photo was taken, decimal degrees. The point MUST lie
  on land inside that country.
{place_rule}

Rules:
- Up to 3 candidates, clearly different places, best first. probability: calibrated, sums to <= 1.
- clues: max 2 things actually visible in the image, each with what it points to. English.
- Be fast: no long deliberation, every string short."""

PLACE_RULES = {
    "city": """- place: short name of the spot: the nearest notable city/town and, if useful, its state/province,
  e.g. "Marikina, Metro Manila", "Medicine Hat, Alberta", "near Mangaratiba, Rio de Janeiro".
  Latin script exactly as Google Maps labels it.""",
    "region": """- place: the region (state / province / oblast / prefecture), e.g. "Alberta", "Rio de Janeiro",
  "Lviv Oblast". Add a town only if its name is readable in the image. Latin script.""",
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
    "required": ["candidates", "clues"],
    "additionalProperties": False,
}


def locate_prompt(level: str) -> str:
    return LOCATE_PROMPT.replace("{place_rule}", PLACE_RULES.get(level, PLACE_RULES["city"]))


def encode_image(img: Image.Image | str | Path) -> str:
    if not isinstance(img, Image.Image):
        img = Image.open(img)
    img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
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
    level: str = "city"
    usage: Usage = field(default_factory=Usage)
    extra: dict = field(default_factory=dict)

    @property
    def points(self) -> list[dict]:
        """Candidates that lie in the final country — these are drawn on its map."""
        return [c for c in self.places if c["country"] == self.country]


def finalize(seen: dict, verdict: scoring.Verdict, loc: dict | None, error: str | None = None) -> Final:
    """Merges both stages. The map spot has priority over the meta scan."""
    places = []
    for c in (loc or {}).get("candidates", []):
        c = dict(c)
        # the country is defined by where the dot actually is, not by what the model wrote
        c["country"] = country_map.country_at(c["lat"], c["lon"]) or c["country"]
        places.append(c)
    places.sort(key=lambda c: -c["probability"])
    places = places[:3]

    probs = dict(verdict.top)
    if places:
        country = places[0]["country"]
        conf = sum(c["probability"] for c in places if c["country"] == country)
        conf = min(max(conf, probs.get(country, 0.0)), 1.0)
    else:
        country, conf = verdict.country, verdict.confidence

    return Final(
        country=country,
        confidence=conf,
        places=places,
        clues=(loc or {}).get("clues", [])[:2],
        metas=[e for e in verdict.evidence if e.points > 0 and (not e.countries or country in e.countries)],
        others=[(c, p) for c, p in verdict.top if c != country][:3],
        seen=seen,
        corrected_from=verdict.country if country != verdict.country else None,
        locate_error=error,
    )


class Analyzer:
    def __init__(self, settings: Settings, features: dict[str, dict] | None = None):
        self.settings = settings
        country_map.configure(settings.data_dir)
        self.features = features if features is not None else scoring.load_features(settings.data_dir / "features.json")
        cache = settings.cache_dir
        self.eyes = make_provider(settings.eyes, settings.provider(settings.eyes.provider),
                                  EYES_PROMPT + catalog_text(self.features), EYES_SCHEMA, cache)
        self.locator = None
        if settings.use_locate:
            self.locator = make_provider(settings.locate, settings.provider(settings.locate.provider),
                                         locate_prompt(settings.level), LOCATE_SCHEMA, cache)

    @property
    def label(self) -> str:
        s = self.settings
        stages = self.eyes.label + (f" + {self.locator.label}" if self.locator else "")
        return f"level={s.level} speed={s.speed} [{stages}]"

    def prewarm(self) -> None:
        """Starts provider processes / connections in advance so the hotkey does not wait."""
        self.eyes.prewarm()
        if self.locator:
            self.locator.prewarm()

    async def analyze(self, img) -> tuple[dict, scoring.Verdict | None, float]:
        """Stage 1 only (country from metas)."""
        t = time.perf_counter()
        seen, _ = await self.eyes.ask(encode_image(img), "Analyze this screenshot.")
        elapsed = time.perf_counter() - t
        if not seen.get("is_street_view"):
            return seen, None, elapsed
        return seen, scoring.score(seen, self.features), elapsed

    def locate_hint(self, verdict: scoring.Verdict) -> str:
        top = [(c, p) for c, p in verdict.top[:3] if p >= 0.05] or verdict.top[:1]
        metas = "; ".join(e.text for e in verdict.evidence if e.points > 0)[:600]
        return ("Hint — likely countries: " + ", ".join(f"{c} ({p:.0%})" for c, p in top)
                + (f"\nMetas found: {metas}" if metas else "")
                + "\nWhere exactly was this taken?")

    async def run(self, img) -> Final | None:
        """Full pipeline -> one final answer, or None if there is no Street View on the screen."""
        if self.locator and self.settings.parallel:
            return await self._run_parallel(img)
        t = time.perf_counter()
        b64 = encode_image(img)
        seen, usage = await self.eyes.ask(b64, "Analyze this screenshot.")
        t_eyes = time.perf_counter() - t
        if not seen.get("is_street_view"):
            return None
        verdict = scoring.score(seen, self.features)
        loc, err = None, None
        if self.locator:
            try:
                loc, u = await self.locator.ask(b64, self.locate_hint(verdict))
                usage = usage + u
            except Exception as e:  # no map spot — still show the country from metas
                err = str(e)
        final = finalize(seen, verdict, loc, err)
        final.secs = time.perf_counter() - t
        final.level = self.settings.level
        final.usage = usage
        final.extra = {"eyes_s": t_eyes, "meta_country": verdict.country}
        if self.locator:
            final.extra["locate_s"] = final.secs - t_eyes
        return final

    async def _run_parallel(self, img) -> Final | None:
        """Both stages at once; the locator gets no meta hint. Time = the slower stage."""
        t = time.perf_counter()
        b64 = encode_image(img)

        async def timed(coro):
            r = await coro
            return r, time.perf_counter() - t

        eyes_task = asyncio.create_task(timed(self.eyes.ask(b64, "Analyze this screenshot.")))
        loc_task = asyncio.create_task(timed(self.locator.ask(b64, "Where exactly was this taken?")))
        (seen, usage), t_eyes = await eyes_task
        if not seen.get("is_street_view"):
            loc_task.cancel()
            return None
        loc, err = None, None
        try:
            (loc, u), t_loc = await loc_task
            usage = usage + u
        except Exception as e:
            t_loc, err = time.perf_counter() - t, str(e)
        verdict = scoring.score(seen, self.features)
        final = finalize(seen, verdict, loc, err)
        final.secs = time.perf_counter() - t
        final.level = self.settings.level
        final.usage = usage
        final.extra = {"eyes_s": t_eyes, "locate_s": t_loc, "meta_country": verdict.country}
        return final

    async def close(self) -> None:
        await self.eyes.close()
        if self.locator:
            await self.locator.close()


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
    if f.locate_error:
        print(f"     ! locate failed: {f.locate_error}")
