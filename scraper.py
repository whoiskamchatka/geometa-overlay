"""Step 1: downloads all metas from geometas.com into data/metas.json (+ images into data/img/).

Usage:
    python scraper.py            # text + images
    python scraper.py --no-images
"""
import argparse
import json
import re
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE = "https://geometas.com"
ROOT = Path(__file__).parent
DATA = ROOT / "data"
IMG_DIR = DATA / "img"
PAGE_DELAY = 0.7  # seconds between page requests, to be gentle with the site

session = requests.Session()
session.headers["User-Agent"] = "geometa-overlay-scraper/0.1 (personal use)"


def get_soup(path: str) -> BeautifulSoup:
    r = session.get(BASE + path, timeout=30)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")


def list_countries() -> list[tuple[str, str, str]]:
    """[(slug, name, region)] from the home page."""
    soup = get_soup("/")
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


def parse_country(slug: str) -> list[dict]:
    soup = get_soup(f"/metas/countries/{slug}/")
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-images", action="store_true")
    args = ap.parse_args()

    DATA.mkdir(exist_ok=True)
    countries = list_countries()
    print(f"Countries: {len(countries)}")

    by_id: dict[str, dict] = {}
    for i, (slug, name, region) in enumerate(countries, 1):
        try:
            metas = parse_country(slug)
        except requests.RequestException as e:
            print(f"  ! {slug}: {e}")
            continue
        for m in metas:
            entry = by_id.setdefault(m["id"], {**m, "countries": []})
            if name not in entry["countries"]:
                entry["countries"].append(name)
            entry.setdefault("regions", [])
            if region and region not in entry["regions"]:
                entry["regions"].append(region)
        print(f"[{i}/{len(countries)}] {name}: {len(metas)}")
        time.sleep(PAGE_DELAY)

    metas = sorted(by_id.values(), key=lambda m: (m["countries"][0], m["categories"]))
    (DATA / "metas.json").write_text(json.dumps(metas, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Saved metas: {len(metas)} -> data/metas.json")

    if args.no_images:
        return
    IMG_DIR.mkdir(exist_ok=True)
    for i, m in enumerate(metas, 1):
        dest = IMG_DIR / f"{m['id']}.jpg"
        if dest.exists():
            continue
        try:
            r = session.get(m["image_url"], timeout=30)
            r.raise_for_status()
            dest.write_bytes(r.content)
        except requests.RequestException as e:
            print(f"  ! img {m['id']}: {e}")
        if i % 50 == 0:
            print(f"  images: {i}/{len(metas)}")
        time.sleep(0.15)
    print("Images done -> data/img/")


if __name__ == "__main__":
    main()
