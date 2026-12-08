"""Checkpoint sampling, per-route risk summaries and the route recommendation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cmp_to_key

from . import geo, timeline
from .risk import Conditions, RiskLevel, assess
from .routing import Route
from .weather import HourlySeries, snap

INTERVALS_MI = (10, 25, 50)
LEVEL_KEYS = [lvl.key for lvl in RiskLevel]


@dataclass
class CheckpointPlan:
    """Where/when a checkpoint is, independent of the weather."""

    mile: float
    lat: float
    lon: float
    drive_s: float
    clock_s: float
    weight_mi: float  # route miles this checkpoint represents


def plan_checkpoints(route: Route, interval_mi: float, hos: bool) -> list[CheckpointPlan]:
    """Checkpoints at mile 0, N, 2N, … and the destination.

    Each checkpoint "owns" the route miles halfway to its neighbours, so the
    weights always add up to the route length (used for miles-at-risk totals).
    """
    total_mi = route.distance_m / geo.METERS_PER_MILE
    miles = [k * interval_mi for k in range(int(total_mi // interval_mi) + 1)]
    if total_mi - miles[-1] > 0.05:
        miles.append(total_mi)
    out = []
    for i, mi in enumerate(miles):
        d_m = mi * geo.METERS_PER_MILE
        lat, lon = geo.interpolate_along(route.coords, route.cum_m, d_m)
        drive_s = geo.interpolate_value(route.cum_m, route.cum_s, d_m)
        lo = (miles[i - 1] + mi) / 2 if i > 0 else mi
        hi = (miles[i + 1] + mi) / 2 if i < len(miles) - 1 else mi
        out.append(CheckpointPlan(mi, lat, lon, drive_s, timeline.clock_offset(drive_s, hos), hi - lo))
    return out


def _conditions_dict(c: Conditions) -> dict:
    return {
        "wind_mph": round(c.wind_mph, 1),
        "gust_mph": None if c.gust_mph is None else round(c.gust_mph, 1),
        "rain_in_hr": round(c.rain_in_hr, 3),
        "snow_in_hr": round(c.snow_in_hr, 3),
        "weather_code": c.weather_code,
    }


def evaluate_checkpoints(plans, series: dict, departure: datetime, load_lb: float, delay_s: float = 0.0):
    """Weather + risk at every checkpoint. Returns a list of dicts."""
    out = []
    for cp in plans:
        eta = departure + timedelta(seconds=cp.clock_s + delay_s)
        s: HourlySeries | None = series.get(snap(cp.lat, cp.lon))
        cond = s.at(eta) if s else None
        item = {
            "mile": round(cp.mile, 1),
            "lat": round(cp.lat, 5),
            "lon": round(cp.lon, 5),
            "eta": eta.isoformat(),
            "elapsed_s": round(cp.clock_s + delay_s),
            "weight_mi": cp.weight_mi,
        }
        if cond is None:
            item.update({"weather": None, "risk": None, "level": "unknown", "score": None})
        else:
            a = assess(cond, load_lb)
            item.update({"weather": _conditions_dict(cond), "risk": a.as_dict(), "level": a.level.key, "score": int(a.level)})
        out.append(item)
    return out


def summarize(checkpoints: list[dict]) -> dict:
    miles = {k: 0.0 for k in LEVEL_KEYS + ["unknown"]}
    weighted, known = 0.0, 0.0
    max_score = -1
    for cp in checkpoints:
        miles[cp["level"]] += cp["weight_mi"]
        if cp["score"] is not None:
            weighted += cp["score"] * cp["weight_mi"]
            known += cp["weight_mi"]
            max_score = max(max_score, cp["score"])
    return {
        "miles_by_level": {k: round(v, 1) for k, v in miles.items()},
        "avg_risk": round(weighted / known, 3) if known else None,
        "max_level": RiskLevel(max_score).key if max_score >= 0 else "unknown",
        "hazards": _hazard_segments(checkpoints),
    }


def _hazard_segments(checkpoints: list[dict]) -> list[dict]:
    """Contiguous stretches at High or worse, for the route summary."""
    segs: list[dict] = []
    cur = None
    for cp in checkpoints:
        score = cp["score"]
        if score is not None and score >= RiskLevel.HIGH:
            mi_lo = cp["mile"] - cp["weight_mi"] / 2 if cur is None else None
            if cur is None:
                cur = {"from_mile": max(0.0, round(mi_lo, 1)), "to_mile": cp["mile"], "level_score": score,
                       "drivers": set(cp["risk"]["drivers"]), "first_eta": cp["eta"]}
            cur["to_mile"] = cp["mile"]
            cur["level_score"] = max(cur["level_score"], score)
            cur["drivers"].update(cp["risk"]["drivers"])
        elif cur is not None:
            segs.append(cur)
            cur = None
    if cur is not None:
        segs.append(cur)
    return [
        {
            "from_mile": s["from_mile"],
            "to_mile": round(s["to_mile"], 1),
            "level": RiskLevel(s["level_score"]).key,
            "drivers": sorted(s["drivers"]),
            "first_eta": s["first_eta"],
        }
        for s in segs
    ]


# ---------------------------------------------------------------- recommendation
# Lexicographic preference from the brief, with "No Travel" treated as the worst
# kind of severe exposure and checked first. Small tolerances keep rounding noise
# (e.g. 0.3 mi of checkpoint weighting) from deciding the outcome.
CRITERIA = (
    ("no_travel_miles", 1.0, "No Travel miles", "mi"),
    ("severe_miles", 1.0, "Severe miles", "mi"),
    ("high_miles", 1.0, "High miles", "mi"),
    ("avg_risk", 0.05, "average risk", ""),
    ("duration_s", 60.0, "travel time", "s"),
)


def criteria_values(route_summary: dict, duration_s: float) -> dict:
    m = route_summary["miles_by_level"]
    return {
        "no_travel_miles": m["no_travel"],
        "severe_miles": m["severe"],
        "high_miles": m["high"],
        "avg_risk": route_summary["avg_risk"] if route_summary["avg_risk"] is not None else 99.0,
        "duration_s": duration_s,
    }


def _compare(a: dict, b: dict) -> int:
    for key, tol, *_ in CRITERIA:
        diff = a[key] - b[key]
        if abs(diff) > tol:
            return -1 if diff < 0 else 1
    return 0


def _fmt_duration(s: float) -> str:
    h, m = divmod(int(round(s / 60)), 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


def _fmt(key: str, v: float) -> str:
    if key == "duration_s":
        return _fmt_duration(v)
    if key == "avg_risk":
        return f"{v:.2f}"
    return f"{v:.0f} mi"


def recommend(candidates: list[dict]) -> dict:
    """candidates: [{"id": "A", "values": criteria_values(...)}, ...] → recommendation."""
    ranked = sorted(candidates, key=cmp_to_key(lambda a, b: _compare(a["values"], b["values"])))
    best = ranked[0]
    reasons = []
    for other in ranked[1:]:
        for key, tol, label, _ in CRITERIA:
            bv, ov = best["values"][key], other["values"][key]
            if abs(bv - ov) > tol:
                verb = "shorter" if key == "duration_s" else ("lower" if key == "avg_risk" else "fewer")
                reasons.append(
                    {
                        "vs": other["id"],
                        "criterion": key,
                        "text": f"vs Route {other['id']}: {verb} {label} ({_fmt(key, bv)} vs {_fmt(key, ov)})",
                    }
                )
                break
        else:
            reasons.append({"vs": other["id"], "criterion": None, "text": f"vs Route {other['id']}: equivalent"})
    v = best["values"]
    if v["no_travel_miles"] > 1.0:
        status = "no_travel"
        headline = f"Route {best['id']} is the least exposed option, but it still crosses No Travel conditions."
    elif v["severe_miles"] > 1.0:
        status = "caution"
        headline = f"Route {best['id']} minimises Severe exposure, but some Severe weather remains."
    else:
        status = "ok"
        headline = f"Route {best['id']} is recommended."
    return {"route_id": best["id"], "ranking": [c["id"] for c in ranked], "status": status, "headline": headline,
            "reasons": reasons}
