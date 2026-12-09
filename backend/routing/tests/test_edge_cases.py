"""No-route answers and heatmap windows for trips longer than 48 h."""

from datetime import datetime, timedelta, timezone

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from routing import demo
from routing.services import routing
from routing.services.http import ProviderError

DALLAS = {"lat": 32.7767, "lon": -96.797}
HONOLULU = {"lat": 21.3069, "lon": -157.8583}
DENVER = {"lat": 39.7392, "lon": -104.9903}


def departure():
    return (datetime.now(timezone.utc) + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)


def test_no_route_is_a_clear_422_without_asking_the_fallback_server(monkeypatch, settings):
    cache.clear()
    settings.TRUCK_ROUTING = {**settings.TRUCK_ROUTING, "ORS_API_KEY": "", "OSRM_URLS": ["https://a", "https://b"]}
    calls = []

    def no_route(provider, url, **kwargs):
        calls.append(url)
        raise ProviderError("OSRM", "HTTP 400", http_status=400,
                            body={"code": "NoRoute", "message": "Impossible route between points"})

    monkeypatch.setattr(routing, "get_json", no_route)
    res = APIClient().post("/api/plan", {"origin": DALLAS, "destination": HONOLULU,
                                         "departure": departure().isoformat(), "load_lb": 20_000}, format="json")
    assert res.status_code == 422
    assert "No drivable route" in res.json()["error"]
    assert len(calls) == 1  # the second server is not asked


def test_outage_still_falls_back_to_the_next_osrm_server(monkeypatch, settings):
    settings.TRUCK_ROUTING = {**settings.TRUCK_ROUTING, "OSRM_URLS": ["https://a", "https://b"]}
    monkeypatch.setattr(routing, "_osrm_preferred", [])
    calls = []

    def flaky(provider, url, **kwargs):
        calls.append(url)
        if url.startswith("https://a"):
            raise ProviderError("OSRM", "HTTP 503", http_status=503)
        return {"code": "Ok", "routes": []}

    monkeypatch.setattr(routing, "get_json", flaky)
    assert routing._osrm_get("1,2;3,4", {}) == {"code": "Ok", "routes": []}
    assert [c.split("/")[2] for c in calls] == ["a", "b"]


@pytest.mark.parametrize("offset", [0, 48])
def test_heatmap_window_can_start_later_in_the_trip(monkeypatch, offset):
    cache.clear()
    demo.install(monkeypatch)
    client = APIClient()
    plan = client.post("/api/plan", {"origin": DALLAS, "destination": DENVER,
                                     "departure": departure().isoformat(), "load_lb": 30_000}, format="json").json()
    res = client.post("/api/heatmap", {"corridor": plan["corridor"], "departure": plan["departure"],
                                       "load_lb": 30_000, "offset_hours": offset}, format="json")
    assert res.status_code == 200, res.content
    hm = res.json()
    start = datetime.fromisoformat(hm["start"])
    assert start - datetime.fromisoformat(plan["departure"]) == timedelta(hours=offset)
    assert hm["offset_hours"] == offset and hm["hours"] == 48
    assert all(v is not None for v in hm["fields"]["wind"])
