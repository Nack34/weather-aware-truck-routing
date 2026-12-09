"""Weather grid along the trip corridor for the 0–48 h heatmap.

The grid is regular in longitude and in *Web-Mercator y* (not latitude), so the
frontend can paint it as a single image stretched over the map bounds without
any re-projection error. Only cells within the corridor around the routes are
queried; the rest are transparent. Values are returned for every hour from the
departure time (h = 0…48) so the slider never waits on the network.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from . import geo
from .risk import Conditions, assess
from .weather import MAX_FORECAST_DAYS, forecast_window, resolve_series, snap

TARGET_CELLS = 220  # weather points per heatmap (keeps us well inside API rate limits)
MAX_DIM = 90


def corridor_width_m(route_len_m: float) -> float:
    return min(max(0.06 * route_len_m, 25 * geo.METERS_PER_MILE), 60 * geo.METERS_PER_MILE)


def _local_xy(p, lat0):
    k = math.cos(math.radians(lat0)) * 111_320.0
    return (p[1] * k, p[0] * 110_540.0)


def build_grid(corridors: list[list[geo.LatLon]]) -> dict:
    pts = [p for c in corridors for p in c]
    lats = [p[0] for p in pts]
    lons = [p[1] for p in pts]
    lat0 = (min(lats) + max(lats)) / 2
    longest = max(geo.cumulative_distances(c)[-1] for c in corridors if len(c) > 1) if pts else 0
    width = corridor_width_m(longest)

    # Bounding box padded by the corridor width.
    pad_lat = width / 110_540.0
    pad_lon = width / (111_320.0 * math.cos(math.radians(lat0)))
    south, north = min(lats) - pad_lat, max(lats) + pad_lat
    west, east = min(lons) - pad_lon, max(lons) + pad_lon

    # Choose a cell size so the corridor contains roughly TARGET_CELLS cells.
    total_len = sum(geo.cumulative_distances(c)[-1] for c in corridors if len(c) > 1)
    corridor_area = max(total_len * 2 * width * 0.6, 1.0)  # routes overlap a lot; 0.6 is empirical
    cell_m = math.sqrt(corridor_area / TARGET_CELLS)
    cell_m = max(cell_m, 6_000)  # finer than ~6 km is below forecast-model resolution

    ys, yn = geo.mercator_y(south), geo.mercator_y(north)
    # Mercator scale at the centre latitude converts metres to y units.
    m_per_y = geo.EARTH_RADIUS_M * math.cos(math.radians(lat0))
    nx = max(4, min(MAX_DIM, round((east - west) * 111_320.0 * math.cos(math.radians(lat0)) / cell_m)))
    ny = max(4, min(MAX_DIM, round((yn - ys) * m_per_y / cell_m)))
    dlon = (east - west) / nx
    dy = (yn - ys) / ny

    # Spatial hash of the corridor points for nearest-distance tests.
    bucket_m = width
    hashed: dict[tuple[int, int], list[tuple[float, float]]] = {}
    for p in pts:
        x, y = _local_xy(p, lat0)
        hashed.setdefault((int(x // bucket_m), int(y // bucket_m)), []).append((x, y))

    reach = width + 0.5 * math.hypot(cell_m, cell_m)
    inside = [False] * (nx * ny)
    centers = []
    for j in range(ny):
        lat = geo.inverse_mercator_y(yn - (j + 0.5) * dy)  # row 0 is the northern edge
        for i in range(nx):
            lon = west + (i + 0.5) * dlon
            centers.append((lat, lon))
            x, y = _local_xy((lat, lon), lat0)
            bx, by = int(x // bucket_m), int(y // bucket_m)
            r2 = reach * reach
            hit = False
            for di in (-2, -1, 0, 1, 2):
                for dj in (-2, -1, 0, 1, 2):
                    for qx, qy in hashed.get((bx + di, by + dj), ()):
                        if (qx - x) ** 2 + (qy - y) ** 2 <= r2:
                            hit = True
                            break
                    if hit:
                        break
                if hit:
                    break
            inside[j * nx + i] = hit

    cells = [k for k, v in enumerate(inside) if v]
    return {
        "nx": nx,
        "ny": ny,
        "bounds": [[south, west], [north, east]],
        "cells": cells,
        "centers": [centers[k] for k in cells],
        "corridor_width_mi": round(width / geo.METERS_PER_MILE, 1),
    }


def build_heatmap(
    corridors: list[list[geo.LatLon]],
    departure: datetime,
    load_lb: float,
    hours: int = 48,
    client_weather: dict | None = None,
    offset_hours: int = 0,
) -> dict:
    """Hourly grid for [departure + offset, departure + offset + hours].

    The slider always spans 48 h (as the brief asks); trips longer than that are
    viewed through consecutive windows (offset 0, 48, 96 … h after departure).
    """
    window_start = departure + timedelta(hours=offset_hours)
    # Never ask past the forecast horizon: the last window may be shorter.
    horizon_h = (datetime.now(timezone.utc) + timedelta(days=MAX_FORECAST_DAYS) - window_start).total_seconds() / 3600
    hours = max(1, min(hours, int(horizon_h)))
    grid = build_grid(corridors)
    start, length = forecast_window(window_start, hours + 1)
    series = resolve_series(grid["centers"], start, length, client_weather)
    n = len(grid["centers"])
    wind = [None] * ((hours + 1) * n)
    rain = [None] * ((hours + 1) * n)
    snow = [None] * ((hours + 1) * n)
    risk = [None] * ((hours + 1) * n)
    for k, (lat, lon) in enumerate(grid["centers"]):
        s = series.get(snap(lat, lon))
        if s is None:
            continue
        for h in range(hours + 1):
            c: Conditions | None = s.at(window_start + timedelta(hours=h))
            if c is None:
                continue
            idx = h * n + k
            wind[idx] = round(c.wind_mph, 1)
            rain[idx] = round(c.rain_in_hr, 3)
            snow[idx] = round(c.snow_in_hr, 3)
            risk[idx] = int(assess(c, load_lb).level)
    return {
        "nx": grid["nx"],
        "ny": grid["ny"],
        "bounds": [[round(v, 5) for v in b] for b in grid["bounds"]],
        "cells": grid["cells"],
        "hours": hours,
        "offset_hours": offset_hours,
        "start": window_start.isoformat(),
        "corridor_width_mi": grid["corridor_width_mi"],
        "fields": {"risk": risk, "wind": wind, "rain": rain, "snow": snow},
    }
