"""Small, dependency-free geodesy helpers (WGS84 sphere approximation).

Coordinates are always (lat, lon) tuples in degrees inside the backend; provider
adapters convert from GeoJSON's (lon, lat) order at the boundary.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from typing import Sequence

EARTH_RADIUS_M = 6_371_008.8
METERS_PER_MILE = 1609.344

LatLon = tuple[float, float]


def haversine_m(a: LatLon, b: LatLon) -> float:
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def cumulative_distances(coords: Sequence[LatLon]) -> list[float]:
    """Cumulative distance in metres at every vertex (first vertex = 0)."""
    out = [0.0]
    for i in range(1, len(coords)):
        out.append(out[-1] + haversine_m(coords[i - 1], coords[i]))
    return out


def interpolate_along(coords: Sequence[LatLon], cum: Sequence[float], distance_m: float) -> LatLon:
    """Point located `distance_m` along the polyline (clamped to its ends)."""
    if distance_m <= 0:
        return coords[0]
    if distance_m >= cum[-1]:
        return coords[-1]
    i = bisect_right(cum, distance_m) - 1
    seg = cum[i + 1] - cum[i]
    t = 0.0 if seg <= 0 else (distance_m - cum[i]) / seg
    (la1, lo1), (la2, lo2) = coords[i], coords[i + 1]
    return (la1 + (la2 - la1) * t, lo1 + (lo2 - lo1) * t)


def interpolate_value(xs: Sequence[float], ys: Sequence[float], x: float) -> float:
    """Piecewise-linear interpolation of y(x) for monotonically increasing xs."""
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    i = bisect_right(xs, x) - 1
    span = xs[i + 1] - xs[i]
    t = 0.0 if span <= 0 else (x - xs[i]) / span
    return ys[i] + (ys[i + 1] - ys[i]) * t


def destination_point(origin: LatLon, bearing_deg: float, distance_m: float) -> LatLon:
    lat1, lon1 = math.radians(origin[0]), math.radians(origin[1])
    brg = math.radians(bearing_deg)
    d = distance_m / EARTH_RADIUS_M
    lat2 = math.asin(math.sin(lat1) * math.cos(d) + math.cos(lat1) * math.sin(d) * math.cos(brg))
    lon2 = lon1 + math.atan2(
        math.sin(brg) * math.sin(d) * math.cos(lat1), math.cos(d) - math.sin(lat1) * math.sin(lat2)
    )
    return (math.degrees(lat2), (math.degrees(lon2) + 540) % 360 - 180)


def initial_bearing(a: LatLon, b: LatLon) -> float:
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    dlon = math.radians(b[1] - a[1])
    x = math.sin(dlon) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def simplify_indices(coords: Sequence[LatLon], tolerance_m: float) -> list[int]:
    """Douglas–Peucker simplification; returns the indices of kept vertices.

    Uses a local equirectangular projection, which is accurate enough for the
    tens-of-metres tolerances used for drawing routes.
    """
    n = len(coords)
    if n <= 2:
        return list(range(n))
    lat0 = math.radians(sum(c[0] for c in coords) / n)
    kx = math.cos(lat0) * EARTH_RADIUS_M * math.pi / 180
    ky = EARTH_RADIUS_M * math.pi / 180
    pts = [(c[1] * kx, c[0] * ky) for c in coords]
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    tol2 = tolerance_m * tolerance_m
    while stack:
        start, end = stack.pop()
        (x1, y1), (x2, y2) = pts[start], pts[end]
        dx, dy = x2 - x1, y2 - y1
        seg2 = dx * dx + dy * dy
        best_i, best_d2 = -1, tol2
        for i in range(start + 1, end):
            px, py = pts[i]
            if seg2 == 0:
                d2 = (px - x1) ** 2 + (py - y1) ** 2
            else:
                t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / seg2))
                d2 = (px - x1 - t * dx) ** 2 + (py - y1 - t * dy) ** 2
            if d2 > best_d2:
                best_i, best_d2 = i, d2
        if best_i != -1:
            keep[best_i] = True
            stack.append((start, best_i))
            stack.append((best_i, end))
    return [i for i, k in enumerate(keep) if k]


def resample(coords: Sequence[LatLon], cum: Sequence[float], step_m: float) -> list[LatLon]:
    """Points every `step_m` along a polyline (always includes both ends)."""
    total = cum[-1]
    if total <= 0:
        return [coords[0]]
    count = max(1, int(total // step_m))
    pts = [interpolate_along(coords, cum, k * step_m) for k in range(count + 1)]
    if total - count * step_m > 1:
        pts.append(coords[-1])
    return pts


def overlap_ratio(candidate: Sequence[LatLon], reference: Sequence[LatLon], threshold_m: float) -> float:
    """Share of `candidate` sample points lying within `threshold_m` of any `reference` point.

    Both inputs should be resampled at roughly the same spacing. A coarse spatial
    hash keeps this O(n) for long routes.
    """
    if not candidate:
        return 1.0
    cell = threshold_m / 111_000.0 * 1.05  # degrees of latitude
    max_lat = max(abs(p[0]) for p in list(candidate) + list(reference))
    cell_lon = cell / max(0.05, math.cos(math.radians(min(max_lat, 87.0))))
    grid: dict[tuple[int, int], list[LatLon]] = {}
    for p in reference:
        grid.setdefault((int(p[0] // cell), int(p[1] // cell_lon)), []).append(p)
    hits = 0
    for p in candidate:
        ci, cj = int(p[0] // cell), int(p[1] // cell_lon)
        found = False
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for q in grid.get((ci + di, cj + dj), ()):
                    if haversine_m(p, q) <= threshold_m:
                        found = True
                        break
                if found:
                    break
            if found:
                break
        hits += found
    return hits / len(candidate)


def mercator_y(lat: float) -> float:
    lat = max(-85.0, min(85.0, lat))
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def inverse_mercator_y(y: float) -> float:
    return math.degrees(2 * math.atan(math.exp(y)) - math.pi / 2)
