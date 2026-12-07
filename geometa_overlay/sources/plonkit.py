"""Plonk It (plonkit.net) -> <data_dir>/sources/plonkit/metas.json (+ images in img/).

The Plonk It Guide to GeoGuessr is licensed CC BY-NC-SA 4.0 (stated on plonkit.net/guide):
non-commercial use, with attribution, derivatives under the same license. Every record keeps
the source URL and the license. The data is downloaded by each user for personal use and is
not redistributed by this project.

Every guide page embeds its content as JSON (<script id="__PRELOADED_DATA__">), so one request
per country is enough.

    geometa scrape --source plonkit [--images] [--only poland,japan]
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from ..countries import COUNTRIES
from .fetch import Blocked, PoliteFetcher

NAME = "plonkit"
BASE = "https://www.plonkit.net"
LICENSE = "CC BY-NC-SA 4.0"
ATTRIBUTION = "Plonk It Guide to GeoGuessr (plonkit.net)"

# sitemap pages that are not country guides
NOT_GUIDES = {"", "guide", "maps", "leaderboard", "regional", "highscores", "top", "speedruns", "rules",
              "rules-solo", "rules-assisted", "map", "tools", "submit", "changelog", "feedback", "veteran",
              "guide-editor", "donate", "beginners-guide", "spillover-countries"}

# Plonk It guide title -> our country name (countries.py), for names that differ
ALIASES = {
    "united states": "United States of America (USA)",
    "alaska": "United States of America (USA)",
    "hawaii": "United States of America (USA)",
    "united kingdom": "United Kingdom (UK)",
    "united arab emirates": "United Arab Emirates (UAE)",
    "czechia": "Czech Republic",
    "azores": "Portugal",
    "madeira": "Portugal",
}

_PRELOADED = re.compile(r'<script id="__PRELOADED_DATA__" type="application/json">(.*?)</script>', re.S)


def source_dir(data_dir: Path) -> Path:
    return data_dir / "sources" / NAME


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


_BY_NORM = {_norm(c): c for c in COUNTRIES}


def our_country(title: str) -> str | None:
    """Plonk It title -> a name from countries.py, or None if we do not list that country."""
    n = _norm(title)
    if n in ALIASES:
        return ALIASES[n]
    if n in _BY_NORM:
        return _BY_NORM[n]
    for prefix in ("israel",):  # "Israel & West Bank"
        if n.startswith(prefix):
            return _BY_NORM.get(prefix)
    return None


def guide_slugs(fetch: PoliteFetcher) -> list[str]:
    xml = fetch.get_text(BASE + "/sitemap.xml")
    slugs = []
    for loc in re.findall(r"<loc>([^<]+)</loc>", xml):
        slug = urlsplit(loc).path.strip("/")
        if "/" not in slug and slug not in NOT_GUIDES:
            slugs.append(slug)
    return slugs


def preloaded(html: str) -> dict | None:
    m = _PRELOADED.search(html)
    return json.loads(m.group(1)) if m else None


def _level(step_title: str) -> str:
    t = step_title.lower()
    if "regional" in t or "specific" in t:
        return "regional"
    if "spotlight" in t:
        return "spotlight"
    return "country"


def parse_guide(slug: str, data: dict, fetched_at: str = "") -> tuple[dict, list[dict]]:
    """Preloaded page JSON -> (guide summary, meta records)."""
    pub = data["data"]["public"]
    title = pub.get("title") or slug
    country = our_country(title)
    records = []
    for step in pub.get("steps", []):
        for item in step.get("items", []) or []:
            d = item.get("data") or {}
            text = d.get("text")
            if not text:
                continue  # images without text (summary pictures)
            image = (d.get("image") or {}).get("imageUrl") or ""
            records.append({
                "id": f"{NAME}:{slug}:{item.get('id', len(records))}",
                "source": NAME,
                "guide": slug,
                "guide_title": title,
                "country": country or title,
                "listed_country": country is not None,
                "country_code": pub.get("code", ""),
                "continent": (pub.get("cat") or [""])[0],
                "section": step.get("title", ""),
                "level": _level(step.get("title", "")),
                "text": "\n".join(text) if isinstance(text, list) else str(text),
                "image_url": (BASE + image) if image.startswith("/") else image,
                "url": f"{BASE}/{slug}",
                "license": LICENSE,
                "attribution": ATTRIBUTION,
                "fetched_at": fetched_at,
            })
    guide = {
        "slug": slug, "title": title, "country": country, "code": pub.get("code", ""),
        "continent": (pub.get("cat") or [""])[0], "updated_at": pub.get("updatedAt", ""),
        "items": len(records),
        "community_docs": [d.strip() for d in data["data"].get("communityDocs", []) if isinstance(d, str)],
    }
    return guide, records


def scrape(data_dir: Path, images: bool = False, only: list[str] | None = None, delay: float = 1.5) -> Path:
    out_dir = source_dir(data_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fetch = PoliteFetcher(data_dir / "cache" / "http", delay=delay)
    slugs = guide_slugs(fetch)
    if only:
        wanted = {s.strip().lower() for s in only}
        slugs = [s for s in slugs if s in wanted]
    print(f"plonkit: {len(slugs)} guides (CC BY-NC-SA 4.0, personal non-commercial use)")

    fetched = datetime.now(timezone.utc).isoformat(timespec="seconds")
    guides, metas = [], []
    for i, slug in enumerate(slugs, 1):
        try:
            data = preloaded(fetch.get_text(f"{BASE}/{slug}"))
        except Blocked as e:
            print(f"  ! {e}")
            continue
        except Exception as e:
            print(f"  ! {slug}: {e}")
            continue
        if not data or not data.get("success") or "steps" not in (data.get("data", {}).get("public") or {}):
            print(f"  - {slug}: not a guide page, skipped")
            continue
        guide, records = parse_guide(slug, data, fetched)
        guides.append(guide)
        metas += records
        mark = "" if guide["country"] else "  (not in our country list)"
        print(f"  [{i}/{len(slugs)}] {guide['title']}: {len(records)}{mark}")

    path = out_dir / "metas.json"
    if only and path.exists():  # partial run: keep the other guides
        keep = [m for m in json.loads(path.read_text(encoding="utf-8")) if m["guide"] not in {g["slug"] for g in guides}]
        metas = keep + metas
        old = json.loads((out_dir / "guides.json").read_text(encoding="utf-8")) if (out_dir / "guides.json").exists() else []
        guides = [g for g in old if g["slug"] not in {x["slug"] for x in guides}] + guides
    path.write_text(json.dumps(metas, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "guides.json").write_text(json.dumps(guides, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"plonkit: {len(metas)} metas from {len(guides)} guides -> {path}")

    if images:
        todo = [m for m in metas if m["image_url"] and (only is None or m["guide"] in {s.lower() for s in only})]
        new = 0
        for i, m in enumerate(todo, 1):
            name = urlsplit(m["image_url"]).path.rsplit("/", 1)[-1]
            try:
                new += fetch.download(m["image_url"], out_dir / "img" / m["guide"] / name)
            except Exception as e:
                print(f"  ! img {m['image_url']}: {e}")
            if i % 100 == 0:
                print(f"  images: {i}/{len(todo)}")
        print(f"plonkit: {new} new images -> {out_dir / 'img'}")
    return path
