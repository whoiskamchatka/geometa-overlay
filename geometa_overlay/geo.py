"""Distances and GeoGuessr-style points."""
from __future__ import annotations

import math

EARTH_KM = 6371.0088
WORLD_MAP_KM = 14916.862  # GeoGuessr's scale for the world map


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(a)))


def geoguessr_score(km: float, map_km: float = WORLD_MAP_KM) -> int:
    """Approximate GeoGuessr points for a guess `km` away (world map: 5000 at 0 km)."""
    return round(5000 * math.exp(-10 * km / map_km))
