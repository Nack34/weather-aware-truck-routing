"""When Open-Meteo rate-limits the server, the browser fetches the forecast instead."""

from datetime import datetime, timedelta, timezone

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from routing import demo
from routing.services import weather
from routing.services.http import ProviderError

DALLAS = {"lat": 32.7767, "lon": -96.797}
DENVER = {"lat": 39.7392, "lon": -104.9903}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    cache.clear()
    demo.install(monkeypatch)


def departure():
    return (datetime.now(timezone.utc) + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0).isoformat()


def rate_limited(points, start, length):
    raise ProviderError("Open-Meteo", "rate limit reached", status=503, rate_limited=True)


def client_payload(req: dict) -> dict:
    """What the browser builds from Open-Meteo responses (here: the demo storm)."""
    start = datetime.fromisoformat(req["params"]["start_hour"]).replace(tzinfo=timezone.utc)
    end = datetime.fromisoformat(req["params"]["end_hour"]).replace(tzinfo=timezone.utc)
    length = int((end - start).total_seconds() // 3600) + 1
    points = [tuple(p) for p in req["points"]]
    series = demo.fake_fetch_chunk(points, start, length)
    return {
        "start": req["params"]["start_hour"],
        "series": [
            {"lat": lat, "lon": lon, "wind_speed_10m": s.wind, "wind_gusts_10m": s.gust, "rain": s.rain,
             "showers": [0.0] * len(s.rain), "snowfall": s.snow, "weather_code": s.code}
            for (lat, lon), s in zip(points, series)
        ],
    }


def test_plan_falls_back_to_browser_weather_with_identical_result(monkeypatch):
    client = APIClient()
    body = {"origin": DALLAS, "destination": DENVER, "departure": departure(), "load_lb": 45_000}
    expected = client.post("/api/plan", body, format="json").json()  # server-side weather

    cache.clear()
    monkeypatch.setattr(weather, "_fetch_chunk", rate_limited)
    first = client.post("/api/plan", body, format="json")
    assert first.status_code == 202
    req = first.json()["weather_request"]
    assert req["url"].startswith("https://api.open-meteo.com")
    assert len(req["points"]) > 50 and req["chunk"] > 0

    second = client.post("/api/plan", {**body, "weather": client_payload(req)}, format="json")
    assert second.status_code == 200, second.content
    got = second.json()
    assert "browser" in got["forecast_source"]
    for iv in ("10", "25", "50"):
        assert got["analyses"][iv]["recommendation"] == expected["analyses"][iv]["recommendation"]
        for rid, r in expected["analyses"][iv]["routes"].items():
            assert got["analyses"][iv]["routes"][rid]["summary"] == r["summary"]


def test_heatmap_falls_back_to_browser_weather(monkeypatch):
    client = APIClient()
    plan = client.post("/api/plan", {"origin": DALLAS, "destination": DENVER, "departure": departure(),
                                     "load_lb": 30_000}, format="json").json()
    monkeypatch.setattr(weather, "_fetch_chunk", rate_limited)
    body = {"corridor": plan["corridor"], "departure": plan["departure"], "load_lb": 30_000}
    first = client.post("/api/heatmap", body, format="json")
    assert first.status_code == 202
    second = client.post("/api/heatmap", {**body, "weather": client_payload(first.json()["weather_request"])},
                         format="json")
    assert second.status_code == 200
    assert max(v for v in second.json()["fields"]["risk"] if v is not None) >= 2


def test_malformed_client_weather_is_rejected():
    client = APIClient()
    body = {"origin": DALLAS, "destination": DENVER, "departure": departure(), "load_lb": 1_000,
            "weather": {"start": "2026-01-01T00:00", "series": [{"lat": 1, "lon": 2, "rain": ["x"]}]}}
    assert client.post("/api/plan", body, format="json").status_code == 400
