"""geometas.com -> <data_dir>/sources/geometas/metas.json (+ images in img/).

geometas.com imports its content from Plonk It and The Digital Labyrinth and states no license
of its own; the data is downloaded for the user's personal, non-commercial use only.

    geometa scrape --source geometas [--images]
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from .fetch import Blocked, PoliteFetcher

NAME = "geometas"
BASE = "https://geometas.com"
LICENSE = "unspecified (content imported from Plonk It, CC BY-NC-SA 4.0, and The Digital Labyrinth)"


def source_dir(data_dir: Path) -> Path:
    return data_dir / "sources" / NAME


def metas_path(data_dir: Path) -> Path:
    """The metas file; falls back to the pre-0.2 location data/metas.json."""
    new = source_dir(data_dir) / "metas.json"
    legacy = data_dir / "metas.json"
    return legacy if not new.exists() and legacy.exists() else new


def image_path(data_dir: Path, meta_id: str) -> Path:
    new = source_dir(data_dir) / "img" / f"{meta_id}.jpg"
    legacy = data_dir / "img" / f"{meta_id}.jpg"
    return legacy if not new.exists() and legacy.exists() else new


def list_countries(fetch: PoliteFetcher) -> list[tuple[str, str, str]]:
    """[(slug, name, region)] from the home page."""
    soup = BeautifulSoup(fetch.get_text(BASE + "/"), "html.parser")
    out, region = [], None
    for a in soup.select('a[href^="/metas/regions/"], a[href^="/metas/countries/"]'):
        href = a["href"]
        text = " ".join(a.get_text(" ", strip=True).split())
        text = re.sub(r"\s*\(\d+\)\s*$", "", text)  # drop "(7)"
        if href.startswith("/metas/regions/"):
            region = text
            continue
        slug = href.rstrip("/").split("/")[-1]
        # link text looks like "Hungary (9) 🇭🇺 Hungary" — take everything after the flag
        parts = re.split(r"[\U0001F1E6-\U0001F1FF]+", text)
        name = parts[-1].strip() if len(parts) > 1 else text
        out.append((slug, name, region))
    return out


def parse_country(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    metas = []
    for img_link in soup.select('main a[href^="/metas/detail/"] img'):
        card = img_link.find_parent("div", class_="md:grid")
        if card is None:
            continue
        meta_id = img_link.find_parent("a")["href"].rstrip("/").split("/")[-1]
        text_a = [a for a in card.select('a[href^="/metas/detail/"]') if not a.find("img")]
        text = text_a[0].get_text(" ", strip=True) if text_a else ""
        tags = [s.get_text(strip=True) for s in card.select("span")]
        metas.append({"id": meta_id, "text": text, "categories": tags, "image_url": img_link["src"]})
    return metas


def scrape(data_dir: Path, images: bool = False, delay: float = 1.0) -> Path:
    out_dir = source_dir(data_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fetch = PoliteFetcher(data_dir / "cache" / "http", delay=delay)
    countries = list_countries(fetch)
    print(f"geometas: {len(countries)} countries")

    by_id: dict[str, dict] = {}
    for i, (slug, name, region) in enumerate(countries, 1):
        try:
            metas = parse_country(fetch.get_text(f"{BASE}/metas/countries/{slug}/"))
        except Blocked as e:
            print(f"  ! {e}")
            continue
        except Exception as e:
            print(f"  ! {slug}: {e}")
            continue
        for m in metas:
            entry = by_id.setdefault(m["id"], {**m, "countries": []})
            if name not in entry["countries"]:
                entry["countries"].append(name)
            entry.setdefault("regions", [])
            if region and region not in entry["regions"]:
                entry["regions"].append(region)
        print(f"  [{i}/{len(countries)}] {name}: {len(metas)}")

    fetched = datetime.now(timezone.utc).isoformat(timespec="seconds")
    metas = sorted(by_id.values(), key=lambda m: (m["countries"][0], m["categories"]))
    for m in metas:
        m.update(source=NAME, url=f"{BASE}/metas/detail/{m['id']}/", license=LICENSE, fetched_at=fetched)
    path = out_dir / "metas.json"
    path.write_text(json.dumps(metas, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"geometas: {len(metas)} metas -> {path}")

    if images:
        new = reused = 0
        for i, m in enumerate(metas, 1):
            dest = out_dir / "img" / f"{m['id']}.jpg"
            legacy = data_dir / "img" / f"{m['id']}.jpg"
            if not dest.exists() and legacy.exists():  # already downloaded by an older version
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(legacy, dest)
                reused += 1
                continue
            try:
                new += fetch.download(m["image_url"], dest)
            except Exception as e:
                print(f"  ! img {m['id']}: {e}")
            if i % 50 == 0:
                print(f"  images: {i}/{len(metas)}")
        print(f"geometas: {new} new images" + (f", {reused} copied from {data_dir / 'img'}" if reused else "")
              + f" -> {out_dir / 'img'}")
    return path
