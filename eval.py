"""Accuracy and speed check of the full pipeline (country + map spot).

Image sources:
  - eval/<Country>/*.png|jpg  — your own Google Maps screenshots (the honest test);
  - --metas N               — N random geometas meta images (optimistic: the feature is
                               shown close up).

    python eval.py --metas 30
    python eval.py --model opus --effort low
"""
import argparse
import asyncio
import json
import random
import statistics
from pathlib import Path

from analyzer import Analyzer

ROOT = Path(__file__).parent


def collect(n_metas: int, seed: int) -> list[tuple[Path, str]]:
    items = []
    ev = ROOT / "eval"
    if ev.exists():
        for d in ev.iterdir():
            if d.is_dir():
                items += [(p, d.name) for p in d.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg")]
    if n_metas:
        metas = json.loads((ROOT / "data" / "metas.json").read_text(encoding="utf-8"))
        # skip categories that are not visible in a photo, and Language (often just text, no photo)
        metas = [m for m in metas if m["categories"][0] not in ("Coverage", "Driving Direction", "Language")]
        random.Random(seed).shuffle(metas)
        items += [(ROOT / "data" / "img" / f"{m['id']}.jpg", m["countries"][0]) for m in metas[:n_metas]]
    return items


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--metas", type=int, default=0)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--model", default=None)
    ap.add_argument("--effort", default=None)
    ap.add_argument("--parallel", action="store_true", help="run both stages at once (no meta hint)")
    ap.add_argument("--label",default="", help="save per-image results to data/eval_<label>.json")
    args = ap.parse_args()

    items = collect(args.metas, args.seed)
    if not items:
        print("No images: put screenshots into eval/<Country>/ or pass --metas N")
        return
    kw = {k: v for k, v in (("model", args.model), ("effort", args.effort)) if v}
    kw["parallel"] = args.parallel
    an = Analyzer(**kw)
    an.prewarm()

    top1 = top3 = 0
    times, misses, rows = [], [], []
    for i, (path, truth) in enumerate(items, 1):
        try:
            final = await an.run(path)
        except Exception as e:
            print(f"[{i}] {path.name}: error {e}")
            continue
        times.append(final.secs if final else 0)
        rows.append({"image": path.name, "truth": truth, "country": final and final.country,
                     "meta_country": final and final.extra.get("meta_country"),
                     "secs": times[-1], **({k: v for k, v in final.extra.items() if k.endswith("_s")}
                                           if final else {})})
        names = [final.country] + [c for c, _ in final.others[:2]] if final else []
        hit1, hit3 = names[:1] == [truth], truth in names
        top1 += hit1
        top3 += hit3
        mark = "OK " if hit1 else ("~3 " if hit3 else "-- ")
        got = f"{final.country} {final.confidence:.0%}" if final else "no Street View"
        place = final.places[0]["place"] if final and final.places else ""
        print(f"[{i}/{len(items)}] {mark} {truth:<22} -> {got:<28} {place[:30]:<30} {times[-1]:.1f}s")
        if not hit1:
            misses.append((path.name, truth, got))
    await an.close()

    n = len(times)
    print(f"\nTop-1: {top1}/{n} = {top1 / n:.0%}   Top-3: {top3}/{n} = {top3 / n:.0%}")
    print(f"Time: median {statistics.median(times):.1f}s, max {max(times):.1f}s")
    for k in sorted({k for r in rows for k in r if k.endswith("_s")}):
        vals = [r[k] for r in rows if k in r]
        print(f"  {k}: median {statistics.median(vals):.1f}s")
    meta_ok = sum(r["meta_country"] == r["truth"] for r in rows)
    print(f"Meta scan alone was right: {meta_ok}/{n}")
    if args.label:
        out = ROOT / "data" / f"eval_{args.label}.json"
        out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
        print(f"saved -> {out.name}")
    for name, truth, got in misses:
        print(f"  miss: {truth} -> {got}  ({name})")


if __name__ == "__main__":
    asyncio.run(main())
