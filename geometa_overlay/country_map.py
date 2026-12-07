"""Draws the outline of ONE country with the guess dots. Local, no tokens.

Outlines: resources/country_shapes.json, shipped with the package (Natural Earth, public domain).
`geometa build-maps` writes a fresh copy to <data_dir>/country_shapes.json, which then wins.
"""
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

RESOURCE = Path(__file__).parent / "resources" / "country_shapes.json"
_shapes: dict | None = None


def configure(data_dir: Path | None) -> None:
    """Use <data_dir>/country_shapes.json if it exists, else the packaged outlines."""
    global _shapes
    path = data_dir / "country_shapes.json" if data_dir else None
    path = path if path and path.is_file() else RESOURCE
    _shapes = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def shapes() -> dict:
    if _shapes is None:
        configure(None)
    return _shapes

BG = "#15171c"
LAND = "#2b3342"
BORDER = "#6b7a96"
MAIN = "#ff4d4d"
OTHER = "#f0b542"
SS = 3  # supersampling for anti-aliasing


def has_map(country: str) -> bool:
    return country in shapes()


def _in_ring(lon: float, lat: float, ring) -> bool:
    inside = False
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        if (y0 > lat) != (y1 > lat) and lon < x0 + (lat - y0) * (x1 - x0) / (y1 - y0):
            inside = not inside
    return inside


def country_at(lat: float, lon: float) -> str | None:
    """Which country the point lies in (by the outlines). None if at sea / no outline."""
    for country, polys in shapes().items():
        for poly in polys:
            outer = poly[0]
            xs = [p[0] for p in outer]
            ys = [p[1] for p in outer]
            if not (min(xs) <= lon <= max(xs) and min(ys) <= lat <= max(ys)):
                continue
            if _in_ring(lon, lat, outer) and not any(_in_ring(lon, lat, h) for h in poly[1:]):
                return country
    return None


def _area(ring) -> float:
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]))) / 2


def _prepare(country: str, points: list[tuple[float, float]]):
    polys = shapes()[country]
    lons = [p[0] for poly in polys for p in poly[0]]
    # the country crosses the date line (Russia, USA with the Aleutians): shift the west by +360
    shift = max(lons) > 150 and min(lons) < -150

    def fix(lon):
        return lon + 360 if shift and lon < 0 else lon

    polys = [[[(fix(x), y) for x, y in r] for r in poly] for poly in polys]
    points = [(lat, fix(lon)) for lat, lon in points]
    return polys, points


def render(country: str, points: list[tuple[float, float]], width: int = 408, max_h: int = 240) -> Image.Image | None:
    """points: [(lat, lon)], the first one is the main guess. None if there is no outline for the country."""
    if country not in shapes():
        return None
    polys, points = _prepare(country, points)

    # frame: the main parts of the country (without small remote islands) + all points
    areas = [_area(p[0]) for p in polys]
    big = max(areas)
    main_parts = [p for p, a in zip(polys, areas) if a >= big * 0.03]
    xs = [x for p in main_parts for x, _ in p[0]] + [lon for _, lon in points]
    ys = [y for p in main_parts for _, y in p[0]] + [lat for lat, _ in points]
    lon0, lon1, lat0, lat1 = min(xs), max(xs), min(ys), max(ys)
    k = math.cos(math.radians((lat0 + lat1) / 2))  # equirectangular projection, corrected for latitude
    w_deg = max((lon1 - lon0) * k, 0.05)
    h_deg = max(lat1 - lat0, 0.05)
    pad = 0.08
    w_deg, h_deg = w_deg * (1 + 2 * pad), h_deg * (1 + 2 * pad)
    cx, cy = (lon0 + lon1) / 2, (lat0 + lat1) / 2

    scale = min(width / w_deg, max_h / h_deg)
    W, H = width, max(int(h_deg * scale), 110)
    img = Image.new("RGB", (W * SS, H * SS), BG)
    d = ImageDraw.Draw(img)

    def px(lon, lat):
        return ((W / 2 + (lon - cx) * k * scale) * SS, (H / 2 - (lat - cy) * scale) * SS)

    for poly in polys:
        outer = [px(x, y) for x, y in poly[0]]
        if len(outer) > 2:
            d.polygon(outer, fill=LAND, outline=BORDER, width=SS)
        for hole in poly[1:]:  # e.g. Lesotho inside South Africa
            if len(hole) > 2:
                d.polygon([px(x, y) for x, y in hole], fill=BG, outline=BORDER, width=SS)

    def dot(x, y, r, **kw):
        r *= SS
        d.ellipse((x - r, y - r, x + r, y + r), **kw)

    # alternatives are yellow; the main guess is red with a ring, drawn last (on top)
    for i, (lat, lon) in reversed(list(enumerate(points))):
        x, y = px(lon, lat)
        if i == 0:
            dot(x, y, 15, outline=MAIN, width=2 * SS)
            dot(x, y, 8, fill="white")
            dot(x, y, 5.5, fill=MAIN)
        else:
            dot(x, y, 5, fill=OTHER, outline=BG, width=SS)

    return img.resize((W, H), Image.LANCZOS)
