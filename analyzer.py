"""Analysis pipeline: screenshot -> country (metas) -> exact spot on the map -> one final answer.

Stage 1 "eyes": a fast model fills a checklist of features from data/features.json,
                scoring.py turns it into country probabilities.
Stage 2 "locate": the model puts the photo on the map (lat/lon + place name).
Final: the map spot has priority. The country shown is the country the main dot lies in,
       so the country and the dot can never disagree.

Speed:
  - Claude Code processes are started in advance (before the hotkey is pressed);
  - own short system prompts, no Claude Code tools;
  - the image goes straight into the message, answers are strict JSON;
  - every request gets a fresh client (no old screenshots in context), the next one
    warms up in the background.

Debug from the console:
    python analyzer.py shot1.png shot2.jpg
"""
import asyncio
import base64
import io
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, ResultMessage

import country_map
import scoring
from countries import COUNTRIES, SCRIPTS

MODEL = "sonnet"
EFFORT = "low"
MAX_SIDE = 1568
SYSTEM_FILE = Path(__file__).parent / "data" / "system_prompt.md"

CHECK_ORDER = [
    "Google Car", "Coverage", "Driving Direction", "Street Markings", "Bollards", "Chevrons",
    "Guardrails", "Poles", "Sign Posts", "Street Sign", "Street Name", "Milestone Markers",
    "License Plate", "Cars", "Language", "Buildings", "Flora", "Other",
]


def _catalog() -> str:
    by_cat: dict[str, list[dict]] = {}
    for f in scoring.features().values():
        by_cat.setdefault(f["category"], []).append(f)
    order = [c for c in CHECK_ORDER if c in by_cat] + [c for c in by_cat if c not in CHECK_ORDER]
    parts = []
    for cat in order:
        parts.append(f"## {cat}")
        parts += [f"- {f['id']}: {f['look_for']}" for f in by_cat[cat]]
    return "\n".join(parts)


# ---------------------------------------------------------------- stage 1: eyes

SYSTEM = f"""You are the eyes of a GeoGuessr assistant. You get one Google Street View screenshot.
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
{_catalog()}"""

SCHEMA = {
    "type": "json_schema",
    "schema": {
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
                        # no enum: 450 ids do not fit into the Windows command line;
                        # unknown ids are simply ignored by scoring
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
    },
}

# ---------------------------------------------------------------- stage 2: locate

LOCATE_SYSTEM = """You are a top GeoGuessr player. You get one street-level screenshot and a hint:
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
- place: short name of the spot: the nearest notable city/town and, if useful, its state/province,
  e.g. "Marikina, Metro Manila", "Medicine Hat, Alberta", "near Mangaratiba, Rio de Janeiro".
  Latin script exactly as Google Maps labels it.

Rules:
- Up to 3 candidates, clearly different places, best first. probability: calibrated, sums to <= 1.
- clues: max 2 things actually visible in the image, each with what it points to. English.
- Be fast: no long deliberation, every string short."""

LOCATE_SCHEMA = {
    "type": "json_schema",
    "schema": {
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
    },
}


def encode_image(img: Image.Image | str | Path) -> str:
    if not isinstance(img, Image.Image):
        img = Image.open(img)
    img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return base64.b64encode(buf.getvalue()).decode()


def json_instruction(schema: dict) -> str:
    """Appended to a system prompt: answer as plain JSON text in ONE turn.

    Claude Code's structured output (output_format) costs an extra model turn
    (the model calls a StructuredOutput tool, then answers again) — plain JSON is faster.
    """
    return ("\n\n# Output format\nReply with ONLY one JSON object — no prose, no code fences — "
            "that matches this JSON schema:\n" + json.dumps(schema["schema"], separators=(",", ":")))


def parse_json(text: str | None, schema: dict) -> dict:
    """Takes the outermost {...} from the reply and checks the required top-level keys."""
    if not text or "{" not in text:
        raise ValueError("no JSON in the reply")
    data = json.loads(text[text.index("{"): text.rindex("}") + 1])
    missing = [k for k in schema["schema"]["required"] if k not in data]
    if missing:
        raise ValueError(f"JSON is missing {missing}")
    return data


class _WarmPool:
    """Keeps one pre-started Claude Code process with the given options.

    Every request gets a clean client (no history of earlier screenshots),
    and the next one starts warming up right away.
    """

    def __init__(self, options: ClaudeAgentOptions, schema: dict):
        self.options = options
        self.schema = schema
        self._spare: asyncio.Task | None = None

    async def _new_client(self) -> ClaudeSDKClient:
        client = ClaudeSDKClient(self.options)
        await client.connect()
        return client

    def prewarm(self) -> None:
        if self._spare is None:
            self._spare = asyncio.create_task(self._new_client())

    async def ask(self, b64: str, text: str) -> dict:
        try:
            return await self._ask_once(b64, text)
        except ValueError as e:  # broken JSON (rare) — one retry with a fresh client
            print(f"! bad JSON from the model ({e}), retrying")
            return await self._ask_once(b64, text)

    async def _ask_once(self, b64: str, text: str) -> dict:
        self.prewarm()
        task, self._spare = self._spare, None
        client = await task
        self.prewarm()  # the next client warms up while this request runs

        async def msg():
            yield {
                "type": "user",
                "message": {"role": "user", "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
                    {"type": "text", "text": text},
                ]},
                "parent_tool_use_id": None,
            }

        try:
            await client.query(msg())
            result = None
            async for m in client.receive_response():
                if isinstance(m, ResultMessage):
                    result = m
        finally:
            asyncio.create_task(client.disconnect())
        if result is None or result.is_error:
            raise RuntimeError(f"Request failed: {result and (result.subtype, result.errors, result.result)}")
        return parse_json(result.result, self.schema)

    async def close(self) -> None:
        if self._spare:
            task, self._spare = self._spare, None
            await (await task).disconnect()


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
    def __init__(self, model: str = MODEL, effort: str = EFFORT,
                 locate_model: str = "sonnet", locate_effort: str = "low", parallel: bool = False):
        self.parallel = parallel
        # the eyes prompt is big (~16k tokens) — passed as a file, not a command line argument
        SYSTEM_FILE.write_text(SYSTEM + json_instruction(SCHEMA), encoding="utf-8")
        self.eyes = _WarmPool(ClaudeAgentOptions(
            system_prompt={"type": "file", "path": str(SYSTEM_FILE)},
            tools=[], setting_sources=[], model=model, effort=effort,
        ), SCHEMA)
        self.locator = _WarmPool(ClaudeAgentOptions(
            system_prompt=LOCATE_SYSTEM + json_instruction(LOCATE_SCHEMA), tools=[], setting_sources=[],
            model=locate_model, effort=locate_effort,
        ), LOCATE_SCHEMA)

    def prewarm(self) -> None:
        """Starts the Claude Code processes in advance so the hotkey does not wait for them."""
        self.eyes.prewarm()
        self.locator.prewarm()

    async def analyze(self, img) -> tuple[dict, scoring.Verdict | None, float]:
        """Stage 1 only (country from metas). Used by eval.py."""
        t = time.perf_counter()
        seen = await self.eyes.ask(encode_image(img), "Analyze this screenshot.")
        elapsed = time.perf_counter() - t
        if not seen.get("is_street_view"):
            return seen, None, elapsed
        return seen, scoring.score(seen), elapsed

    async def locate(self, b64: str, verdict: scoring.Verdict) -> dict:
        """Stage 2: the spot on the map."""
        top = [(c, p) for c, p in verdict.top[:3] if p >= 0.05] or verdict.top[:1]
        metas = "; ".join(e.text for e in verdict.evidence if e.points > 0)[:600]
        text = ("Hint — likely countries: " + ", ".join(f"{c} ({p:.0%})" for c, p in top)
                + (f"\nMetas found: {metas}" if metas else "")
                + "\nWhere exactly was this taken?")
        return await self.locator.ask(b64, text)

    async def run(self, img) -> Final | None:
        """Full pipeline -> one final answer, or None if there is no Street View on the screen."""
        if self.parallel:
            return await self._run_parallel(img)
        t = time.perf_counter()
        b64 = encode_image(img)
        seen = await self.eyes.ask(b64, "Analyze this screenshot.")
        t_eyes = time.perf_counter() - t
        if not seen.get("is_street_view"):
            return None
        verdict = scoring.score(seen)
        try:
            loc, err = await self.locate(b64, verdict), None
        except Exception as e:  # no map spot — still show the country from metas
            loc, err = None, str(e)
        final = finalize(seen, verdict, loc, err)
        final.secs = time.perf_counter() - t
        final.extra = {"eyes_s": t_eyes, "locate_s": final.secs - t_eyes, "meta_country": verdict.country}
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
        seen, t_eyes = await eyes_task
        if not seen.get("is_street_view"):
            loc_task.cancel()
            return None
        try:
            loc, t_loc = await loc_task
            err = None
        except Exception as e:
            loc, t_loc, err = None, time.perf_counter() - t, str(e)
        verdict = scoring.score(seen)
        final = finalize(seen, verdict, loc, err)
        final.secs = time.perf_counter() - t
        final.extra = {"eyes_s": t_eyes, "locate_s": t_loc, "meta_country": verdict.country}
        return final

    async def close(self) -> None:
        await self.eyes.close()
        await self.locator.close()


def place_line(c: dict, home_country: str | None = None) -> str:
    """'Marikina, Metro Manila'; the country is added if it is not the main one."""
    return c["place"] if c["country"] == home_country else f"{c['country']}: {c['place']}"


def print_final(f: Final | None) -> None:
    if f is None:
        print("  no Street View")
        return
    fix = f"   (metas said {f.corrected_from})" if f.corrected_from else ""
    print(f"  => {f.country} {f.confidence:.0%}   ({f.secs:.1f} s){fix}")
    for c in f.places:
        print(f"     {c['probability']:.0%}  {place_line(c, f.country)}  ({c['lat']:.2f}, {c['lon']:.2f})")
    for c in f.clues:
        print(f"     - {c['clue']} -> {c['points_to']}")
    for e in f.metas[:4]:
        print(f"     +{e.points:<4} {e.text[:90]}")
    if f.locate_error:
        print(f"     ! locate failed: {f.locate_error}")


async def _main(paths: list[str]) -> None:
    an = Analyzer()
    an.prewarm()
    for p in paths:
        print(p)
        print_final(await an.run(p))
    await an.close()


if __name__ == "__main__":
    asyncio.run(_main(sys.argv[1:]))
