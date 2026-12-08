"""Offline demo providers (used by the test-suite and by ``DEMO_MODE=1``).

* Routes: real OSRM responses for Dallas, TX → Denver, CO recorded in
  ``tests/fixtures`` (geometry downsampled, per-segment durations preserved).
  Any origin/destination is accepted; the recorded routes are returned.
* Weather: a synthetic storm that drifts east-north-east across the Texas/
  Oklahoma panhandles, producing every risk level (wind, rain and – north of
  37°N – snow), so the full UI and recommendation logic can be exercised
  without network access.
* Geocoding: a handful of fixed places.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .services import geo, routing, weather
from .services.weather import HourlySeries

FIXTURE = Path(__file__).parent / "tests" / "fixtures" / "osrm_dallas_denver.json"
# The storm is centred on Amarillo ~7 h after departure (when the fastest route
# passes through) and drifts ENE; its position is anchored to the forecast window
# start (one hour before departure), so the demo looks the same at any time.
STORM_PASS = (35.22, -101.83)
STORM_PASS_HOURS = 8.0
STORM_SPEED_MPH = 16.0
STORM_HEADING = 65.0
STORM_SIGMA_M = 85_000.0


def _load():
    return json.loads(FIXTURE.read_text())


def fake_fetch(points, alternatives, load_lb):
    fx = _load()
    if len(points) == 2:
        items = fx["primary"]
        via = None
    else:
        target = points[1]
        best = min(fx["via"], key=lambda v: geo.haversine_m(tuple(v["via"]), target))
        items, via = [best], target
    out = []
    for it in items:
        coords = [tuple(c) for c in it["coords"]]
        route = routing._build_route(coords, [float(d) for d in it["durations"]], sum(it["durations"]),
                                     "demo-via" if via else "demo", cap_speed=True, via=via)
        out.append(route)
    return out


def storm_conditions(lat: float, lon: float, t: datetime, epoch: datetime) -> tuple[float, float, float]:
    hours = (t - epoch).total_seconds() / 3600.0
    shift = (hours - STORM_PASS_HOURS) * STORM_SPEED_MPH * geo.METERS_PER_MILE
    heading = STORM_HEADING if shift >= 0 else (STORM_HEADING + 180) % 360
    center = geo.destination_point(STORM_PASS, heading, abs(shift))
    d = geo.haversine_m((lat, lon), center)
    core = math.exp(-(d * d) / (2 * STORM_SIGMA_M ** 2))
    pulse = 0.85 + 0.15 * math.sin(hours / 3.0)
    wind = 9.0 + 3.0 * math.sin(lat * 3 + lon) + 52.0 * core * pulse
    precip = 1.15 * core ** 1.4 * pulse
    snow_share = min(1.0, max(0.0, (lat - 36.4) / 1.2))
    return wind, precip * (1 - snow_share) * 0.9, precip * snow_share * 3.2


def fake_fetch_chunk(points, start: datetime, length: int):
    epoch = start
    out = []
    for lat, lon in points:
        wind, gust, rain, snow = [], [], [], []
        for h in range(length):
            t = start + timedelta(hours=h)
            w, r, s = storm_conditions(lat, lon, t, epoch)
            wind.append(round(w, 1))
            gust.append(round(w * 1.35, 1))
            rain.append(round(r, 3))
            snow.append(round(s, 3))
        out.append(HourlySeries(start=start, wind=wind, gust=gust, rain=rain, snow=snow, code=[61] * length))
    return out


PLACES = [
    {"label": "Dallas, Texas, United States", "lat": 32.7767, "lon": -96.797, "kind": "city"},
    {"label": "Denver, Colorado, United States", "lat": 39.7392, "lon": -104.9903, "kind": "city"},
    {"label": "Amarillo, Texas, United States", "lat": 35.222, "lon": -101.8313, "kind": "city"},
    {"label": "Wichita, Kansas, United States", "lat": 37.6872, "lon": -97.3301, "kind": "city"},
]


def fake_search(query, limit=6):
    q = query.lower()
    return [p for p in PLACES if q in p["label"].lower()][:limit]


def install(monkeypatch=None):
    """Swap the network-backed providers for the demo ones."""
    from .services import geocoding
    from . import views

    targets = [
        (routing, "_fetch", fake_fetch),
        (weather, "_fetch_chunk", fake_fetch_chunk),
        (geocoding, "search_places", fake_search),
        (views, "search_places", fake_search),
    ]
    for module, name, fn in targets:
        if monkeypatch is not None:
            monkeypatch.setattr(module, name, fn)
        else:
            setattr(module, name, fn)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
