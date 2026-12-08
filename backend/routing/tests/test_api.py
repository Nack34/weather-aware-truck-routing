"""End-to-end API tests using recorded routes and the synthetic demo storm."""

from datetime import datetime, timedelta, timezone

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from routing import demo
from routing.services import geo

DALLAS = {"lat": 32.7767, "lon": -96.797, "label": "Dallas"}
DENVER = {"lat": 39.7392, "lon": -104.9903, "label": "Denver"}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    cache.clear()
    demo.install(monkeypatch)


@pytest.fixture
def client():
    return APIClient()


def departure():
    return (datetime.now(timezone.utc) + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)


def plan(client, load=45_000, **extra):
    body = {"origin": DALLAS, "destination": DENVER, "departure": departure().isoformat(), "load_lb": load, **extra}
    return client.post("/api/plan", body, format="json")


def test_plan_returns_three_distinct_routes_with_checkpoints(client):
    res = plan(client)
    assert res.status_code == 200, res.content
    data = res.json()
    ids = [r["id"] for r in data["routes"]]
    assert ids == ["A", "B", "C"]
    durations = [r["duration_s"] for r in data["routes"]]
    assert durations == sorted(durations)
    # one of the three came from the via-point fallback (OSRM returned two)
    assert any(r["source"].endswith("via") for r in data["routes"])

    for iv in (10, 25, 50):
        analysis = data["analyses"][str(iv)]
        for r in data["routes"]:
            cps = analysis["routes"][r["id"]]["checkpoints"]
            spacing = [b["mile"] - a["mile"] for a, b in zip(cps, cps[1:])]
            assert max(spacing) <= iv + 0.1
            assert sum(c["weight_mi"] for c in cps) == pytest.approx(r["distance_mi"], abs=0.2)
            etas = [datetime.fromisoformat(c["eta"]) for c in cps]
            assert etas == sorted(etas)
            assert all(c["level"] != "unknown" for c in cps)
        assert analysis["recommendation"]["route_id"] in ids


def test_hos_breaks_shift_etas(client):
    with_hos = plan(client).json()
    without = plan(client, hos=False).json()
    a, b = with_hos["routes"][0], without["routes"][0]
    assert a["drive_s"] == b["drive_s"]
    assert 11 * 3600 < a["drive_s"] < 19 * 3600  # ~14 h of driving: one 30-min break + one 10-h rest
    assert [s["kind"] for s in a["stops"]] == ["break", "rest"]
    assert b["stops"] == []
    assert a["duration_s"] == pytest.approx(b["duration_s"] + 10.5 * 3600, abs=2)


def test_storm_produces_risk_and_load_changes_outcome(client):
    light = plan(client, load=10_000).json()["analyses"]["10"]
    heavy = plan(client, load=45_000).json()["analyses"]["10"]
    levels = {cp["level"] for r in heavy["routes"].values() for cp in r["checkpoints"]}
    assert {"low", "high"} <= levels
    sev = lambda a: sum(r["summary"]["miles_by_level"]["severe"] + r["summary"]["miles_by_level"]["no_travel"]
                        for r in a["routes"].values())
    assert sev(heavy) >= sev(light)


def test_recommendation_matches_ordering(client):
    data = plan(client).json()
    for iv, analysis in data["analyses"].items():
        rec = analysis["recommendation"]
        best = analysis["routes"][rec["route_id"]]["summary"]["miles_by_level"]
        for rid, r in analysis["routes"].items():
            m = r["summary"]["miles_by_level"]
            assert best["no_travel"] <= m["no_travel"] + 1.0


def test_validation_errors(client):
    res = client.post("/api/plan", {"origin": DALLAS, "destination": DALLAS, "departure": departure().isoformat(),
                                    "load_lb": 1000}, format="json")
    assert res.status_code == 400
    res = client.post("/api/plan", {"origin": DALLAS, "destination": DENVER, "departure": departure().isoformat(),
                                    "load_lb": -5}, format="json")
    assert res.status_code == 400
    past = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    res = client.post("/api/plan", {"origin": DALLAS, "destination": DENVER, "departure": past, "load_lb": 1000},
                      format="json")
    assert res.status_code == 400 and "past" in res.json()["error"]
    far = (datetime.now(timezone.utc) + timedelta(days=20)).isoformat()
    res = client.post("/api/plan", {"origin": DALLAS, "destination": DENVER, "departure": far, "load_lb": 1000},
                      format="json")
    assert res.status_code == 400 and "horizon" in res.json()["error"]


def test_heatmap_grid(client):
    data = plan(client).json()
    res = client.post("/api/heatmap", {"corridor": data["corridor"], "departure": data["departure"], "load_lb": 45_000},
                      format="json")
    assert res.status_code == 200, res.content
    hm = res.json()
    n = len(hm["cells"])
    assert 60 <= n <= 600
    assert hm["hours"] == 48
    for field in ("risk", "wind", "rain", "snow"):
        assert len(hm["fields"][field]) == 49 * n
    assert max(v for v in hm["fields"]["risk"] if v is not None) >= 2
    # every route point is inside the grid bounds
    (s, w), (no, e) = hm["bounds"]
    for line in data["corridor"]:
        for lat, lon in line:
            assert s <= lat <= no and w <= lon <= e


def test_geocode(client):
    res = client.get("/api/geocode", {"q": "den"})
    assert res.status_code == 200
    assert res.json()["results"][0]["label"].startswith("Denver")


def test_overlap_ratio_detects_identical_and_distinct_lines():
    a = [(30 + i * 0.01, -100.0) for i in range(100)]
    b = [(30 + i * 0.01, -99.0) for i in range(100)]
    assert geo.overlap_ratio(a, a, 300) == 1.0
    assert geo.overlap_ratio(a, b, 300) == 0.0
