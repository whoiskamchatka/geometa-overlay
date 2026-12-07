"""Builds the country outlines for the overlay map: data/country_shapes.json.

Source — Natural Earth 1:50m (public domain):
https://github.com/nvkelso/natural-earth-vector  (geojson/ne_50m_admin_0_countries.geojson)

    python build_maps.py
"""
import json
import urllib.request
from pathlib import Path

from countries import COUNTRIES

DATA = Path(__file__).parent / "data"
SRC = DATA / "ne_50m_admin_0_countries.geojson"
URL = ("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/"
       "geojson/ne_50m_admin_0_countries.geojson")

# our name -> (Natural Earth name, box lon0, lat0, lon1, lat1 to cut out a piece)
ALIASES = {
    "United Arab Emirates (UAE)": ("United Arab Emirates", None),
    "United Kingdom (UK)": ("United Kingdom", None),
    "United States of America (USA)": ("United States of America", None),
    "U.S. Virgin Islands": ("United States Virgin Islands", None),
    "Christmas Island": ("Indian Ocean Territories", (105, -11, 106.5, -10)),
    "Réunion": ("France", (55, -21.6, 56, -20.6)),
}


def ring(coords):
    out = []
    for lon, lat in coords:
        p = [round(lon, 3), round(lat, 3)]
        if not out or out[-1] != p:
            out.append(p)
    return out


def main():
    if not SRC.exists():
        print("Downloading Natural Earth...")
        urllib.request.urlretrieve(URL, SRC)
    feats = json.loads(SRC.read_text(encoding="utf-8"))["features"]

    # exact fields first, fallbacks later (otherwise 'United Kingdom' matches South Georgia via SOVEREIGNT)
    index: dict[str, dict] = {}
    for keys in (("ADMIN", "NAME", "NAME_LONG"), ("NAME_EN", "BRK_NAME", "GEOUNIT")):
        for f in feats:
            for k in keys:
                v = f["properties"].get(k)
                if v:
                    index.setdefault(v.lower(), f)

    shapes, missing = {}, []
    for country in COUNTRIES:
        name, box = ALIASES.get(country, (country, None))
        f = index.get(name.lower())
        if f is None:
            missing.append(country)
            continue
        g = f["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        out = []
        for poly in polys:
            if box:
                lon = sum(p[0] for p in poly[0]) / len(poly[0])
                lat = sum(p[1] for p in poly[0]) / len(poly[0])
                if not (box[0] <= lon <= box[2] and box[1] <= lat <= box[3]):
                    continue
            out.append([ring(r) for r in poly])
        if out:
            shapes[country] = out
        else:
            missing.append(country)

    (DATA / "country_shapes.json").write_text(json.dumps(shapes, separators=(",", ":")), encoding="utf-8")
    size = (DATA / "country_shapes.json").stat().st_size / 1e6
    print(f"Country maps: {len(shapes)}/{len(COUNTRIES)}, {size:.1f} MB")
    if missing:
        print("No outline (the overlay shows text only):", missing)


if __name__ == "__main__":
    main()
