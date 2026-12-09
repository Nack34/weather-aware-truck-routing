"""Orchestrates a trip plan: routes → checkpoints → weather → risk → recommendation."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

from . import geo, timeline
from .analysis import INTERVALS_MI, criteria_values, evaluate_checkpoints, plan_checkpoints, recommend, summarize
from .http import cfg
from .routing import Route, find_routes
from .weather import MAX_FORECAST_DAYS, forecast_window, resolve_series, validate_window

log = logging.getLogger(__name__)

ROUTE_IDS = "ABC"
DELAY_SEARCH_H = 24  # how far ahead we look for a safer departure
GEOMETRY_TOLERANCE_M = 25
CORRIDOR_STEP_M = 8_000


def _route_payload(rid: str, route: Route, departure: datetime, hos: bool) -> dict:
    keep = geo.simplify_indices(route.coords, GEOMETRY_TOLERANCE_M)
    clock_total = timeline.clock_offset(route.duration_s, hos)
    stops = []
    for s in timeline.stops(route.duration_s, hos):
        d_m = geo.interpolate_value(route.cum_s, route.cum_m, s["drive_s"])
        lat, lon = geo.interpolate_along(route.coords, route.cum_m, d_m)
        stops.append(
            {
                "kind": s["kind"],
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "mile": round(d_m / geo.METERS_PER_MILE, 1),
                "elapsed_s": round(s["clock_s"]),
                "duration_s": s["duration_s"],
                "eta": (departure + timedelta(seconds=s["clock_s"])).isoformat(),
            }
        )
    return {
        "id": rid,
        "source": route.source,
        "distance_mi": round(route.distance_m / geo.METERS_PER_MILE, 1),
        "drive_s": round(route.duration_s),
        "duration_s": round(clock_total),
        "arrival": (departure + timedelta(seconds=clock_total)).isoformat(),
        "geometry": [[round(route.coords[i][0], 5), round(route.coords[i][1], 5)] for i in keep],
        # Driving seconds at each geometry vertex; the client maps them to clock
        # time with the same HOS rules to place the truck for the heatmap slider.
        "drive_at_vertex": [round(route.cum_s[i]) for i in keep],
        "stops": stops,
    }


def plan_trip(
    origin: geo.LatLon,
    destination: geo.LatLon,
    departure: datetime,
    load_lb: float,
    hos: bool = True,
    client_weather: dict | None = None,
) -> dict:
    t0 = time.perf_counter()
    departure = departure.astimezone(timezone.utc)
    routes = find_routes(origin, destination, load_lb)
    t_routes = time.perf_counter()

    trip_h = max(timeline.clock_offset(r.duration_s, hos) for r in routes) / 3600.0
    validate_window(departure, trip_h)
    horizon_h = (datetime.now(timezone.utc) + timedelta(days=MAX_FORECAST_DAYS) - departure).total_seconds() / 3600
    hours_needed = min(trip_h + DELAY_SEARCH_H, horizon_h)
    start, length = forecast_window(departure, hours_needed)

    ids = ROUTE_IDS[: len(routes)]
    plans = {(rid, iv): plan_checkpoints(r, iv, hos) for rid, r in zip(ids, routes) for iv in INTERVALS_MI}
    points = [(cp.lat, cp.lon) for cps in plans.values() for cp in cps]
    series = resolve_series(points, start, length, client_weather)
    t_weather = time.perf_counter()

    analyses = {}
    for iv in INTERVALS_MI:
        per_route, candidates = {}, []
        for rid, route in zip(ids, routes):
            cps = evaluate_checkpoints(plans[(rid, iv)], series, departure, load_lb)
            summary = summarize(cps)
            per_route[rid] = {"checkpoints": cps, "summary": summary}
            candidates.append({"id": rid, "values": criteria_values(summary, timeline.clock_offset(route.duration_s, hos))})
        analyses[str(iv)] = {"routes": per_route, "recommendation": recommend(candidates)}

    suggestion = _safer_departure(ids, routes, plans, series, departure, load_lb, hos, analyses)

    log.info(
        "plan: %d routes, %d weather points, routing %.2fs, weather %.2fs, total %.2fs",
        len(routes), len(set(points)), t_routes - t0, t_weather - t_routes, time.perf_counter() - t0,
    )
    return {
        "departure": departure.isoformat(),
        "load_lb": load_lb,
        "hos": hos,
        "provider": "openrouteservice-hgv" if cfg("ORS_API_KEY") else "osrm",
        "intervals": list(INTERVALS_MI),
        "routes": [_route_payload(rid, r, departure, hos) for rid, r in zip(ids, routes)],
        "analyses": analyses,
        "suggestion": suggestion,
        "corridor": [
            [[round(p[0], 4), round(p[1], 4)] for p in geo.resample(r.coords, r.cum_m, CORRIDOR_STEP_M)] for r in routes
        ],
        "forecast_source": "Open-Meteo" + (" (fetched by the browser)" if client_weather is not None else ""),
        "timings_ms": {
            "routing": round((t_routes - t0) * 1000),
            "weather": round((t_weather - t_routes) * 1000),
            "total": round((time.perf_counter() - t0) * 1000),
        },
    }


def _safer_departure(ids, routes, plans, series, departure, load_lb, hos, analyses) -> dict | None:
    """If the best plan has Severe/No Travel miles, find the earliest delay (≤24 h) that avoids them.

    Uses the 10-mile checkpoints (the finest sampling).
    """
    iv = INTERVALS_MI[0]
    rec = analyses[str(iv)]["recommendation"]
    if rec["status"] == "ok":
        return None
    for delay_h in range(1, DELAY_SEARCH_H + 1):
        candidates = []
        for rid, route in zip(ids, routes):
            cps = evaluate_checkpoints(plans[(rid, iv)], series, departure, load_lb, delay_s=delay_h * 3600)
            if any(cp["score"] is None for cp in cps):
                continue  # beyond forecast data
            summary = summarize(cps)
            candidates.append({"id": rid, "values": criteria_values(summary, timeline.clock_offset(route.duration_s, hos))})
        if not candidates:
            break
        best = recommend(candidates)
        if best["status"] == "ok":
            return {
                "delay_h": delay_h,
                "departure": (departure + timedelta(hours=delay_h)).isoformat(),
                "route_id": best["route_id"],
                "text": f"Leaving {delay_h} h later avoids all Severe and No Travel conditions (Route {best['route_id']}).",
            }
    return {"delay_h": None, "text": "No departure in the next 24 h avoids Severe conditions on these routes."}
