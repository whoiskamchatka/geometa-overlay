"""Accuracy, speed and token check of the full pipeline.

Image sources:
  - eval/<Country>/*.png|jpg  — your own Google Maps screenshots (the honest test);
    exact spots, if known, go into eval/labels.csv: file,lat,lon (file relative to eval/);
  - --metas N               — N random geometas meta images (optimistic: the feature is shown
                               close up; country only).

    geometa eval --metas 30
    geometa eval --speed 5 --accuracy 4 --provider anthropic --model claude-sonnet-5-5 --label api
"""
from __future__ import annotations

import asyncio
import csv
import json
import random
import statistics
from pathlib import Path

from .analyzer import Analyzer, usage_line
from .geo import geoguessr_score, haversine_km
from .providers import Usage
from .settings import Settings
from .sources.geometas import image_path, metas_path

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")


def collect(settings: Settings, eval_dir: Path, n_metas: int, seed: int) -> list[dict]:
    items: list[dict] = []
    labels: dict[str, tuple[float, float]] = {}
    lab = eval_dir / "labels.csv"
    if lab.is_file():
        with lab.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                labels[row["file"].replace("\\", "/")] = (float(row["lat"]), float(row["lon"]))
    if eval_dir.is_dir():
        for d in sorted(eval_dir.iterdir()):
            if not d.is_dir():
                continue
            for p in sorted(d.iterdir()):
                if p.suffix.lower() in IMAGE_EXT:
                    rel = f"{d.name}/{p.name}"
                    items.append({"path": p, "country": d.name, "coords": labels.get(rel)})
    if n_metas:
        src = metas_path(settings.data_dir)
        if not src.is_file():
            raise SystemExit(f"{src} not found — run `geometa scrape --source geometas --images` first")
        metas = json.loads(src.read_text(encoding="utf-8"))
        # skip categories that are not visible in a photo, and Language (often just text, no photo)
        metas = [m for m in metas if m["categories"][0] not in ("Coverage", "Driving Direction", "Language")]
        random.Random(seed).shuffle(metas)
        for m in metas[:n_metas]:
            p = image_path(settings.data_dir, m["id"])
            if p.exists():
                items.append({"path": p, "country": m["countries"][0], "coords": None})
    return items


async def run_eval(settings: Settings, eval_dir: Path, n_metas: int = 0, seed: int = 7, label: str = "",
                   items: list[dict] | None = None) -> dict | None:
    """Runs the pipeline over the eval images; returns a summary (see summarize) or None."""
    if items is None:
        items = collect(settings, eval_dir, n_metas, seed)
    if not items:
        print("No images to test on. Either:\n"
              f"  - put your own screenshots into {eval_dir / '<Country>'} (the honest test), or\n"
              "  - use downloaded meta pictures, e.g. 10 of them:  geometa eval --metas 10")
        return None
    an = Analyzer(settings)
    an.prewarm()
    print(f"Evaluating {len(items)} images: {an.label}")

    rows, misses = [], []
    total = Usage()
    for i, it in enumerate(items, 1):
        path, truth = it["path"], it["country"]
        try:
            final = await an.run(path)
        except Exception as e:
            print(f"[{i}] {path.name}: error {e}")
            continue
        row = {"image": str(path.name), "truth": truth, "country": final and final.country,
               "meta_country": final and final.extra.get("meta_country"), "secs": final.secs if final else 0.0}
        names = [final.country] + [c for c, _ in final.others[:2]] if final else []
        row["top1"], row["top3"] = names[:1] == [truth], truth in names
        if final:
            total = total + final.usage
            row["usage"] = final.usage.as_dict()
            row.update({k: v for k, v in final.extra.items() if k.endswith("_s")})
            row["refined"] = bool(final.extra.get("refined"))
            if it["coords"] and final.places:
                km = haversine_km(*it["coords"], final.places[0]["lat"], final.places[0]["lon"])
                row["km"], row["score"] = round(km, 1), geoguessr_score(km)
        rows.append(row)
        mark = "OK " if row["top1"] else ("~3 " if row["top3"] else "-- ")
        got = f"{final.country} {final.confidence:.0%}" if final else "no Street View"
        place = final.places[0]["place"] if final and final.places else ""
        dist = f" {row['km']:>7.0f} km" if "km" in row else ""
        print(f"[{i}/{len(items)}] {mark} {truth:<22} -> {got:<28} {place[:28]:<28}{dist} {row['secs']:.1f}s")
        if not row["top1"]:
            misses.append((path.name, truth, got))
    await an.close()

    n = len(rows)
    if not n:
        return None
    top1, top3 = sum(r["top1"] for r in rows), sum(r["top3"] for r in rows)
    print(f"\n{an.label}")
    print(f"Top-1: {top1}/{n} = {top1 / n:.0%}   Top-3: {top3}/{n} = {top3 / n:.0%}")
    secs = [r["secs"] for r in rows]
    print(f"Time: median {statistics.median(secs):.1f}s, max {max(secs):.1f}s")
    for k in sorted({k for r in rows for k in r if k.endswith("_s")}):
        vals = [r[k] for r in rows if k in r]
        print(f"  {k}: median {statistics.median(vals):.1f}s")
    scored = [r for r in rows if "km" in r]
    if scored:
        print(f"Distance: median {statistics.median(r['km'] for r in scored):.0f} km; "
              f"GeoGuessr points: mean {statistics.mean(r['score'] for r in scored):.0f} ({len(scored)} with exact spots)")
    print(f"Tokens per image: {usage_line(Usage(total.input_tokens // n, total.output_tokens // n, total.cache_read_tokens // n, total.cache_write_tokens // n, (total.cost_usd / n) if total.cost_usd else None))}")
    if any(r["meta_country"] for r in rows):
        meta_ok = sum(r["meta_country"] == r["truth"] for r in rows)
        print(f"Meta scan alone was right: {meta_ok}/{n}")
    refined = sum(1 for r in rows if r.get("refined"))
    if refined:
        print(f"Second look on {refined}/{n} images")
    if label:
        out = settings.data_dir / f"eval_{label}.json"
        out.write_text(json.dumps({"settings": an.label, "rows": rows}, indent=1), encoding="utf-8")
        print(f"saved -> {out}")
    for name, truth, got in misses:
        print(f"  miss: {truth} -> {got}  ({name})")
    return summarize(rows)


def summarize(rows: list[dict]) -> dict:
    """The main numbers of an eval run."""
    n = len(rows)
    usages = [Usage(**r["usage"]) for r in rows if "usage" in r]
    total = sum(usages, Usage())
    k = max(len(usages), 1)
    out = {
        "n": n,
        "top1": round(sum(r["top1"] for r in rows) / n, 3),
        "secs_median": round(statistics.median(r["secs"] for r in rows), 2),
        "tokens": total.total_input // k + total.output_tokens // k,
        "new_tokens": (total.input_tokens + total.cache_write_tokens + total.output_tokens) // k,
        "km_median": None,
        "cost_usd": round(total.cost_usd / k, 5) if total.cost_usd else None,
    }
    scored = [r["km"] for r in rows if "km" in r]
    if scored:
        out["km_median"] = round(statistics.median(scored), 1)
    return out


def run(settings: Settings, eval_dir: Path, n_metas: int, seed: int, label: str) -> None:
    asyncio.run(run_eval(settings, eval_dir, n_metas, seed, label))
