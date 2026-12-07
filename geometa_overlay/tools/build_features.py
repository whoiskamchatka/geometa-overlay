"""Step 2: turns meta texts into a catalog of visual features: data/features.json.

Claude (via Claude Code, on your subscription limits), per meta category:
  - merges the same feature of different countries into one,
  - writes what exactly it looks like in a photo (look_for),
  - lists the countries and how reliable the feature is.

Usage:
    geometa build-features              # all categories (finished ones are skipped)
    geometa build-features Bollards     # rebuild one category only
"""
import json
import re
import time
from pathlib import Path

import anyio
from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

from ..countries import COUNTRIES
from ..sources.geometas import metas_path

MODEL = "opus"
EFFORT = "high"
PARALLEL = 4

SYSTEM = """You are an expert GeoGuessr player and a data engineer.
You convert GeoGuessr "metas" (country-identifying clues) into a catalog of VISUAL FEATURES
that a vision model will later look for in a single Google Street View screenshot.

Rules:
- Merge metas that describe the same visual thing in different countries into ONE feature
  listing all those countries. Split a meta into several features if it contains several
  independent clues.
- look_for: concise English description of exactly what is visible in the image: shape,
  colors, position, pattern, text. Make it specific enough to tell it apart from similar
  features of other countries (e.g. two different bollards must have clearly different
  descriptions). No country names in look_for.
- countries: every country (from the allowed list) where this feature appears according to
  the metas. You may add a country only if you are certain from well-established GeoGuessr
  knowledge that the exact same feature is common there too.
- reliability: "strong" = distinctive and diagnostic when seen; "medium" = useful but
  similar things exist elsewhere; "weak" = generic, only occasionally present, or easy to
  confuse.
- Skip metas that cannot be seen in a street-level screenshot (e.g. pure coverage trivia).
- meta_ids: ids of the source metas.
- id: short snake_case, unique within this category."""


def schema() -> dict:
    return {
        "type": "json_schema",
        "schema": {
            "type": "object",
            "properties": {
                "features": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "look_for": {"type": "string"},
                            "countries": {"type": "array", "items": {"type": "string", "enum": COUNTRIES}},
                            "reliability": {"type": "string", "enum": ["strong", "medium", "weak"]},
                            "meta_ids": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["id", "look_for", "countries", "reliability", "meta_ids"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["features"],
            "additionalProperties": False,
        },
    }


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


async def build_category(cat: str, metas: list[dict], sem: anyio.Semaphore, raw: Path) -> None:
    out_file = raw / f"{slug(cat)}.json"
    lines = [f"[{m['id']}] ({', '.join(m['countries'])}) {m['text']}" for m in metas]
    prompt = (
        f"Category: {cat}\n\nAllowed countries: {', '.join(COUNTRIES)}\n\n"
        f"Metas ({len(metas)}):\n" + "\n".join(lines)
    )
    opts = ClaudeAgentOptions(
        system_prompt=SYSTEM, tools=[], setting_sources=[], model=MODEL,
        effort=EFFORT, output_format=schema(),
    )
    async with sem:
        t = time.time()
        print(f"-> {cat}: {len(metas)} metas...")
        result = None
        async for msg in query(prompt=prompt, options=opts):
            if isinstance(msg, ResultMessage):
                result = msg
        if result is None or result.is_error or not result.structured_output:
            print(f"!! {cat}: error {result and (result.subtype, result.errors)}")
            return
        feats = result.structured_output["features"]
        out_file.write_text(json.dumps(feats, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"ok {cat}: {len(feats)} features in {time.time() - t:.0f} s")


def merge(metas: list[dict], data_dir: Path) -> None:
    """Merges <data_dir>/features_raw/*.json into <data_dir>/features.json and validates it."""
    raw = data_dir / "features_raw"
    by_cat = {slug(c): c for m in metas for c in m["categories"]}
    meta_ids = {m["id"] for m in metas}
    features, used = [], set()
    for f in sorted(raw.glob("*.json")):
        cat = by_cat.get(f.stem, f.stem)
        for feat in json.loads(f.read_text(encoding="utf-8")):
            feat["id"] = f"{f.stem}.{slug(feat['id'])}"
            feat["category"] = cat
            feat["countries"] = sorted(set(feat["countries"]) & set(COUNTRIES))
            feat["meta_ids"] = [i for i in feat["meta_ids"] if i in meta_ids]
            if not feat["countries"]:
                continue
            used.update(feat["meta_ids"])
            features.append(feat)

    ids = [f["id"] for f in features]
    dupes = {i for i in ids if ids.count(i) > 1}
    for f in features:  # make ids unique just in case
        if f["id"] in dupes:
            f["id"] += "_" + f["meta_ids"][0][:4] if f["meta_ids"] else ""

    (data_dir / "features.json").write_text(
        json.dumps({"features": features}, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    skipped = [m for m in metas if m["id"] not in used]
    print(f"\nfeatures.json: {len(features)} features, metas covered {len(used)}/{len(metas)}")
    if skipped:
        print("Not in the catalog:")
        for m in skipped:
            print(f"  - [{m['categories'][0]}] {m['countries'][0]}: {m['text'][:90]}")


async def build(data_dir: Path, only: list[str]) -> None:
    src = metas_path(data_dir)
    if not src.is_file():
        raise SystemExit(f"{src} not found — run `geometa scrape --source geometas` first")
    metas = json.loads(src.read_text(encoding="utf-8"))
    raw = data_dir / "features_raw"
    raw.mkdir(parents=True, exist_ok=True)
    cats: dict[str, list[dict]] = {}
    for m in metas:
        cats.setdefault(m["categories"][0], []).append(m)

    if only:
        todo = [c for c in cats if c in only]
    else:
        todo = [c for c in cats if not (raw / f"{slug(c)}.json").exists()]
    print(f"Categories to process: {len(todo)}")

    sem = anyio.Semaphore(PARALLEL)
    async with anyio.create_task_group() as tg:
        for c in todo:
            tg.start_soon(build_category, c, cats[c], sem, raw)
    merge(metas, data_dir)



def run(data_dir: Path, only: list[str]) -> None:
    anyio.run(build, data_dir, only)
