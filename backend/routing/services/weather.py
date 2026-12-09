"""Hourly point forecasts from Open-Meteo (no key required).

Variables (US units requested from the API):

* ``wind_speed_10m`` / ``wind_gusts_10m`` – mph, instantaneous at the hour.
* ``rain`` + ``showers`` – inches accumulated over the *preceding* hour, i.e. an
  in/hr rate. ``rain`` is large-scale rain, ``showers`` convective rain; together
  they are the liquid precipitation rate.
* ``snowfall`` – inches of snow accumulated over the preceding hour (in/hr).

Sampling at an arbitrary instant ``t``: wind is linearly interpolated between
the surrounding hours; precipitation uses the hourly bucket that contains ``t``.

Many points are fetched per request (Open-Meteo accepts comma-separated
coordinate lists), in parallel, and cached per snapped coordinate.
"""

from __future__ import annotations

import logging
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from django.core.cache import cache

from .http import ProviderError, cfg, get_json
from .risk import Conditions

log = logging.getLogger(__name__)

HOURLY_VARS = ("wind_speed_10m", "wind_gusts_10m", "rain", "showers", "snowfall", "weather_code")
SNAP_DEG = 0.05  # ~5 km; finer than the weather models' useful resolution for this purpose
CHUNK = 80  # locations per request
MAX_FORECAST_DAYS = 15  # keep a margin below Open-Meteo's 16-day horizon


def snap(lat: float, lon: float) -> tuple[float, float]:
    return (round(round(lat / SNAP_DEG) * SNAP_DEG, 4), round(round(lon / SNAP_DEG) * SNAP_DEG, 4))


@dataclass
class HourlySeries:
    start: datetime  # UTC, on the hour; values[i] is valid at start + i hours
    wind: list[float | None]
    gust: list[float | None]
    rain: list[float | None]  # rain + showers, in/hr
    snow: list[float | None]
    code: list[int | None]

    def _epoch_index(self, t: datetime) -> float:
        return (t - self.start).total_seconds() / 3600.0

    def at(self, t: datetime) -> Conditions | None:
        """Conditions at instant t, or None when outside the forecast data."""
        x = self._epoch_index(t)
        n = len(self.wind)
        if x < 0 or x > n - 1:
            return None
        i0 = int(math.floor(x))
        i1 = min(i0 + 1, n - 1)
        frac = x - i0
        w0, w1 = self.wind[i0], self.wind[i1]
        if w0 is None or w1 is None:
            return None
        g0, g1 = self.gust[i0], self.gust[i1]
        gust = None if g0 is None or g1 is None else g0 + (g1 - g0) * frac
        # Precip at index k is the total over the hour ending at k, so an instant in
        # [k-1, k) belongs to bucket k.
        b = min(n - 1, i0 + 1)
        rain, snow = self.rain[b], self.snow[b]
        if rain is None or snow is None:
            return None
        return Conditions(
            wind_mph=w0 + (w1 - w0) * frac,
            rain_in_hr=rain,
            snow_in_hr=snow,
            gust_mph=gust,
            weather_code=self.code[b],
        )

    def hourly(self, hour_index: int) -> Conditions | None:
        """Conditions for the hour starting at start + hour_index (used by the heatmap)."""
        return self.at(self.start + timedelta(hours=hour_index))


def forecast_window(departure: datetime, hours_needed: float) -> tuple[datetime, int]:
    """Start hour and length (in hours, rounded up to whole days for cache reuse)."""
    start = departure.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    length = int(math.ceil((hours_needed + 3) / 24.0) * 24)
    return start, length


def validate_window(departure: datetime, hours_needed: float) -> None:
    now = datetime.now(timezone.utc)
    if departure < now - timedelta(hours=2):
        raise ProviderError("Open-Meteo", "Departure time is in the past.", status=400)
    if departure + timedelta(hours=hours_needed) > now + timedelta(days=MAX_FORECAST_DAYS):
        raise ProviderError(
            "Open-Meteo",
            f"The trip extends past the {MAX_FORECAST_DAYS}-day forecast horizon; choose an earlier departure.",
            status=400,
        )


def _parse(entry: dict, start: datetime, length: int) -> HourlySeries:
    h = entry.get("hourly") or {}
    times = h.get("time") or []
    if not times:
        raise ProviderError("Open-Meteo", "empty hourly forecast")
    first = datetime.fromisoformat(times[0]).replace(tzinfo=timezone.utc)
    rain = h.get("rain") or [None] * len(times)
    showers = h.get("showers") or [0.0] * len(times)
    combined = [None if r is None else r + (s or 0.0) for r, s in zip(rain, showers)]
    return HourlySeries(
        start=first,
        wind=h.get("wind_speed_10m") or [None] * len(times),
        gust=h.get("wind_gusts_10m") or [None] * len(times),
        rain=combined,
        snow=h.get("snowfall") or [None] * len(times),
        code=h.get("weather_code") or [None] * len(times),
    )


def _fetch_chunk(points: list[tuple[float, float]], start: datetime, length: int) -> list[HourlySeries]:
    end = start + timedelta(hours=length - 1)
    params = {
        "latitude": ",".join(f"{p[0]:.4f}" for p in points),
        "longitude": ",".join(f"{p[1]:.4f}" for p in points),
        "hourly": ",".join(HOURLY_VARS),
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timezone": "GMT",
        "start_hour": start.strftime("%Y-%m-%dT%H:%M"),
        "end_hour": end.strftime("%Y-%m-%dT%H:%M"),
    }
    if cfg("OPEN_METEO_API_KEY"):
        params["apikey"] = cfg("OPEN_METEO_API_KEY")
    data = get_json("Open-Meteo", cfg("OPEN_METEO_URL"), params=params)
    entries = data if isinstance(data, list) else [data]
    if len(entries) != len(points):
        raise ProviderError("Open-Meteo", f"expected {len(points)} locations, got {len(entries)}")
    return [_parse(e, start, length) for e in entries]


class WeatherNeeded(Exception):
    """Open-Meteo refused the server (shared cloud IPs exhaust its free per-IP quota).

    The view answers 202 with this request; the browser fetches the same forecast
    with its own quota and re-sends the plan request with the data attached.
    """

    def __init__(self, points: list[tuple[float, float]], start: datetime, length: int):
        super().__init__("weather data required from client")
        self.points, self.start, self.length = points, start, length

    def as_request(self) -> dict:
        end = self.start + timedelta(hours=self.length - 1)
        return {
            "url": PUBLIC_URL,
            "points": [[lat, lon] for lat, lon in self.points],
            "hourly": list(HOURLY_VARS),
            "params": {
                "wind_speed_unit": "mph",
                "precipitation_unit": "inch",
                "timezone": "GMT",
                "start_hour": self.start.strftime("%Y-%m-%dT%H:%M"),
                "end_hour": end.strftime("%Y-%m-%dT%H:%M"),
            },
            "chunk": CHUNK,
        }


PUBLIC_URL = "https://api.open-meteo.com/v1/forecast"
MAX_CLIENT_POINTS = 2000


def series_from_client(payload: dict, start: datetime, length: int) -> dict[tuple[float, float], HourlySeries]:
    """Parse forecasts the browser fetched from Open-Meteo (same variables and units)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("series"), list):
        raise ProviderError("Open-Meteo", "malformed client weather payload", status=400)
    items = payload["series"]
    if len(items) > MAX_CLIENT_POINTS:
        raise ProviderError("Open-Meteo", "too many weather points", status=400)
    try:
        first = datetime.fromisoformat(str(payload.get("start"))).replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise ProviderError("Open-Meteo", "invalid weather start time", status=400) from exc
    out: dict[tuple[float, float], HourlySeries] = {}
    for item in items:
        try:
            lat, lon = float(item["lat"]), float(item["lon"])
            hourly = {k: list(item[k]) for k in ("wind_speed_10m", "wind_gusts_10m", "rain", "showers", "snowfall")}
            hourly["weather_code"] = list(item.get("weather_code") or [None] * len(hourly["rain"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError("Open-Meteo", "malformed client weather entry", status=400) from exc
        n = len(hourly["wind_speed_10m"])
        if n == 0 or n > 24 * 17 or any(len(v) != n for v in hourly.values()):
            raise ProviderError("Open-Meteo", "inconsistent client weather arrays", status=400)
        for key, values in hourly.items():
            if any(v is not None and not isinstance(v, (int, float)) for v in values):
                raise ProviderError("Open-Meteo", f"non-numeric value in {key}", status=400)
        hourly["time"] = [(first + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(n)]
        out[snap(lat, lon)] = _parse({"hourly": hourly}, start, length)
    return out


def resolve_series(points, start: datetime, length: int, client_weather: dict | None = None):
    """Server-side forecasts, or the client's when supplied; WeatherNeeded if the server is rate limited."""
    if client_weather is not None:
        return series_from_client(client_weather, start, length)
    try:
        return get_series(points, start, length)
    except ProviderError as exc:
        if exc.rate_limited:
            raise WeatherNeeded(list(dict.fromkeys(snap(*p) for p in points)), start, length) from exc
        raise


def get_series(points: list[tuple[float, float]], start: datetime, length: int) -> dict[tuple[float, float], HourlySeries]:
    """Hourly series for each (snapped) point. Keys are the snapped coordinates."""
    snapped = list(dict.fromkeys(snap(*p) for p in points))
    stamp = start.strftime("%Y%m%d%H")
    keys = {p: f"wx:{p[0]:.4f},{p[1]:.4f}:{stamp}:{length}" for p in snapped}
    cached = cache.get_many(list(keys.values()))
    out: dict[tuple[float, float], HourlySeries] = {}
    missing = []
    for p in snapped:
        hit = cached.get(keys[p])
        if hit is not None:
            out[p] = hit
        else:
            missing.append(p)
    if missing:
        chunks = [missing[i : i + CHUNK] for i in range(0, len(missing), CHUNK)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda c: _fetch_chunk(c, start, length), chunks))
        fresh = {}
        for chunk, series in zip(chunks, results):
            for p, s in zip(chunk, series):
                out[p] = s
                fresh[keys[p]] = s
        cache.set_many(fresh, cfg("WEATHER_CACHE_TTL_S"))
        log.info("weather: %d cached, %d fetched in %d request(s)", len(snapped) - len(missing), len(missing), len(chunks))
    return out
