"""Route generation: always tries to return three distinct, sensible options.

Providers
---------
* OpenRouteService ``driving-hgv`` (truck profile; honours the load weight) when
  ``ORS_API_KEY`` is set.
* Public OSRM (car profile) otherwise. Segment speeds are capped at
  ``TRUCK_SPEED_CAP_MPH`` so ETAs reflect truck speeds rather than car speeds.

Alternatives
------------
Routing engines often return fewer than three alternatives (OSRM regularly
returns one or two; ORS only offers alternatives on short trips). To always
offer three choices we add "via" detours: the fastest route is pushed sideways
through a waypoint offset perpendicular to the trip, and the router snaps it to
the nearest sensible road corridor. Candidates that mostly overlap an existing
option, or are much slower than the fastest, are discarded.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from django.core.cache import cache

from . import geo
from .http import ProviderError, cfg, get_json, post_json

log = logging.getLogger(__name__)

NO_ROUTE_MESSAGE = (
    "No drivable route between these places. They may be separated by water, or too far from a road; "
    "pick points that are connected by road."
)
OSRM_NO_ROUTE_CODES = {"NoRoute", "NoSegment"}

MAX_ROUTES = 3
MAX_SLOWDOWN = 1.6  # discard alternatives >60% slower than the fastest route
MAX_OVERLAP = 0.75  # discard alternatives sharing >75% of their length with another
OVERLAP_SAMPLE_M = 1_000
OVERLAP_THRESHOLD_M = 350


@dataclass
class Route:
    coords: list[geo.LatLon]
    cum_m: list[float]  # cumulative distance at each vertex (m)
    cum_s: list[float]  # cumulative *driving* time at each vertex (s)
    source: str
    via: geo.LatLon | None = None
    samples: list[geo.LatLon] = field(default_factory=list, repr=False)

    @property
    def distance_m(self) -> float:
        return self.cum_m[-1]

    @property
    def duration_s(self) -> float:
        return self.cum_s[-1]

    def sample_points(self) -> list[geo.LatLon]:
        if not self.samples:
            self.samples = geo.resample(self.coords, self.cum_m, OVERLAP_SAMPLE_M)
        return self.samples


def _build_route(coords: list[geo.LatLon], seg_durations: list[float] | None, total_s: float, source: str,
                 cap_speed: bool, via=None) -> Route:
    cum_m = geo.cumulative_distances(coords)
    seg_d = [cum_m[i + 1] - cum_m[i] for i in range(len(coords) - 1)]
    if seg_durations is None or len(seg_durations) != len(seg_d):
        # Distribute the total proportionally to distance (uniform speed).
        total_m = cum_m[-1] or 1.0
        seg_durations = [total_s * d / total_m for d in seg_d]
    if cap_speed:
        cap_mps = cfg("TRUCK_SPEED_CAP_MPH") * geo.METERS_PER_MILE / 3600
        seg_durations = [max(t, d / cap_mps) for t, d in zip(seg_durations, seg_d)]
    cum_s = [0.0]
    for t in seg_durations:
        cum_s.append(cum_s[-1] + max(0.0, t))
    return Route(coords=coords, cum_m=cum_m, cum_s=cum_s, source=source, via=via)


# --------------------------------------------------------------------------- OSRM
_osrm_preferred: list[str] = []  # host that answered last, tried first


def _osrm_get(path: str, params: dict) -> dict:
    """GET from the first OSRM server that answers (public servers can rate-limit or block)."""
    hosts = list(dict.fromkeys(_osrm_preferred + list(cfg("OSRM_URLS"))))
    last: ProviderError | None = None
    for host in hosts:
        try:
            data = get_json("OSRM", f"{host.rstrip('/')}/route/v1/driving/{path}", params=params)
        except ProviderError as exc:
            if exc.body.get("code") in OSRM_NO_ROUTE_CODES:
                # A valid answer: asking another server would only repeat it.
                raise ProviderError("OSRM", NO_ROUTE_MESSAGE, status=422) from exc
            last = exc
            continue
        if host not in _osrm_preferred[:1]:
            _osrm_preferred[:] = [host]
        return data
    raise last or ProviderError("OSRM", "no routing server configured")


def _osrm(points: list[geo.LatLon], alternatives: int) -> list[Route]:
    path = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in points)
    params = {
        "overview": "full",
        "geometries": "geojson",
        "annotations": "duration,distance",
        "steps": "false",
    }
    if alternatives and len(points) == 2:
        params["alternatives"] = str(alternatives)
    data = _osrm_get(path, params)
    if data.get("code") != "Ok" or not data.get("routes"):
        raise ProviderError("OSRM", NO_ROUTE_MESSAGE, status=422)
    routes = []
    via = points[1] if len(points) == 3 else None
    for r in data["routes"]:
        coords = [(lat, lon) for lon, lat in r["geometry"]["coordinates"]]
        durations: list[float] = []
        for leg in r.get("legs", []):
            durations.extend(leg.get("annotation", {}).get("duration", []))
        source = "osrm-via" if via else "osrm"
        routes.append(_build_route(coords, durations or None, r["duration"], source, cap_speed=True, via=via))
    return routes


# ---------------------------------------------------------------------------- ORS
def _ors(points: list[geo.LatLon], alternatives: int, load_lb: float) -> list[Route]:
    body = {
        "coordinates": [[lon, lat] for lat, lon in points],
        "instructions": True,
        "geometry_simplify": False,
        "options": {
            "vehicle_type": "hgv",
            "profile_params": {"restrictions": {"weight": round(load_lb * 0.00045359237 + 15, 1)}},
        },
    }
    if alternatives and len(points) == 2:
        body["alternative_routes"] = {"target_count": alternatives, "share_factor": 0.6, "weight_factor": 1.6}
    url = f"{cfg('ORS_URL').rstrip('/')}/v2/directions/driving-hgv/geojson"
    headers = {"Authorization": cfg("ORS_API_KEY"), "Content-Type": "application/json"}
    try:
        data = post_json("OpenRouteService", url, json=body, headers=headers)
    except ProviderError as exc:
        if exc.http_status == 404:
            raise ProviderError("OpenRouteService", NO_ROUTE_MESSAGE, status=422) from exc
        if "alternative_routes" not in body:
            raise
        # ORS rejects alternatives on long trips; retry for the single best route.
        body.pop("alternative_routes")
        data = post_json("OpenRouteService", url, json=body, headers=headers)
    routes = []
    via = points[1] if len(points) == 3 else None
    for feat in data.get("features", []):
        coords = [(c[1], c[0]) for c in feat["geometry"]["coordinates"]]
        seg_dur = [0.0] * (len(coords) - 1)
        # Spread each step's duration over its vertices, proportional to distance.
        for seg in feat["properties"].get("segments", []):
            for step in seg.get("steps", []):
                a, b = step["way_points"]
                if b <= a:
                    continue
                lens = [geo.haversine_m(coords[i], coords[i + 1]) for i in range(a, b)]
                total = sum(lens) or 1.0
                for k, i in enumerate(range(a, b)):
                    seg_dur[i] += step["duration"] * lens[k] / total
        total_s = feat["properties"]["summary"].get("duration", sum(seg_dur))
        routes.append(_build_route(coords, seg_dur, total_s, "ors-via" if via else "ors", cap_speed=False, via=via))
    if not routes:
        raise ProviderError("OpenRouteService", "no route found", status=422)
    return routes


def _fetch(points: list[geo.LatLon], alternatives: int, load_lb: float) -> list[Route]:
    if cfg("ORS_API_KEY"):
        return _ors(points, alternatives, load_lb)
    return _osrm(points, alternatives)


# ------------------------------------------------------------------- alternatives
def _is_distinct(candidate: Route, accepted: list[Route]) -> bool:
    cand = candidate.sample_points()
    return all(
        geo.overlap_ratio(cand, other.sample_points(), OVERLAP_THRESHOLD_M) <= MAX_OVERLAP for other in accepted
    )


def _via_candidates(origin: geo.LatLon, destination: geo.LatLon, fastest: Route) -> list[list[geo.LatLon]]:
    straight = geo.haversine_m(origin, destination)
    bearing = geo.initial_bearing(origin, destination)
    plans = [(0.5, 0.15), (0.5, 0.30), (0.35, 0.22), (0.65, 0.22)]
    out = []
    for frac, mag in plans:
        anchor = geo.interpolate_along(fastest.coords, fastest.cum_m, fastest.distance_m * frac)
        offset = min(max(straight * mag, 4_000), 160_000)
        for side in (90, -90):
            via = geo.destination_point(anchor, (bearing + side) % 360, offset)
            out.append([origin, via, destination])
    return out


def _try_fetch(points, load_lb) -> list[Route]:
    try:
        return _fetch(points, 0, load_lb)
    except ProviderError as exc:
        log.info("via candidate rejected: %s", exc)
        return []


def find_routes(origin: geo.LatLon, destination: geo.LatLon, load_lb: float) -> list[Route]:
    provider = "ors" if cfg("ORS_API_KEY") else "osrm"
    load_bucket = int(load_lb // 5000) if provider == "ors" else 0
    key = "route:{}:{:.4f},{:.4f}:{:.4f},{:.4f}:{}".format(provider, *origin, *destination, load_bucket)
    cached = cache.get(key)
    if cached is not None:
        return cached

    primary = _fetch([origin, destination], MAX_ROUTES, load_lb)
    primary.sort(key=lambda r: r.duration_s)
    fastest = primary[0]
    accepted: list[Route] = [fastest]
    for r in primary[1:]:
        if r.duration_s <= fastest.duration_s * MAX_SLOWDOWN and _is_distinct(r, accepted):
            accepted.append(r)

    if len(accepted) < MAX_ROUTES:
        candidates = _via_candidates(origin, destination, fastest)
        # First batch: the closer detours on both sides; then wider / shifted ones.
        for batch in (candidates[:4], candidates[4:]):
            if len(accepted) >= MAX_ROUTES:
                break
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda pts: _try_fetch(pts, load_lb), batch))
            found = sorted((r for rs in results for r in rs), key=lambda r: r.duration_s)
            for r in found:
                if len(accepted) >= MAX_ROUTES:
                    break
                if r.duration_s <= fastest.duration_s * MAX_SLOWDOWN and _is_distinct(r, accepted):
                    accepted.append(r)

    accepted.sort(key=lambda r: r.duration_s)
    cache.set(key, accepted, cfg("ROUTE_CACHE_TTL_S"))
    return accepted
