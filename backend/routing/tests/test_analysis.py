import pytest

from routing.services import geo
from routing.services.analysis import plan_checkpoints, recommend, summarize
from routing.services.routing import _build_route


def straight_route(miles: float, mph: float = 60):
    # A due-north line; 1° latitude ≈ 69.1 mi.
    n = 200
    coords = [(30 + (miles / 69.09) * i / n, -100.0) for i in range(n + 1)]
    cum = geo.cumulative_distances(coords)
    seg = [(cum[i + 1] - cum[i]) / (mph * geo.METERS_PER_MILE / 3600) for i in range(n)]
    return _build_route(coords, seg, sum(seg), "test", cap_speed=False)


@pytest.mark.parametrize("interval", [10, 25, 50])
def test_checkpoints_cover_route_and_weights_sum_to_length(interval):
    r = straight_route(237)
    total = r.distance_m / geo.METERS_PER_MILE
    cps = plan_checkpoints(r, interval, hos=False)
    assert cps[0].mile == 0
    assert cps[-1].mile == pytest.approx(total)
    assert all(b.mile - a.mile <= interval + 1e-6 for a, b in zip(cps, cps[1:]))
    assert sum(c.weight_mi for c in cps) == pytest.approx(total)
    # ETAs follow the driving profile (60 mph)
    assert cps[1].clock_s == pytest.approx(interval / 60 * 3600, rel=1e-3)


def test_checkpoint_etas_include_hos_breaks():
    r = straight_route(600, mph=50)  # 12 h of driving
    cps = plan_checkpoints(r, 50, hos=True)
    last = cps[-1]
    assert last.drive_s == pytest.approx(12 * 3600, rel=1e-3)
    assert last.clock_s == pytest.approx((12 + 0.5 + 10) * 3600, rel=1e-3)


def _cp(level, score, miles=10):
    return {"level": level, "score": score, "weight_mi": miles, "mile": 0, "eta": "x", "risk": {"drivers": ["wind"]}}


def test_summary_miles_and_average():
    s = summarize([_cp("low", 0), _cp("high", 2), _cp("severe", 3), _cp("unknown", None)])
    assert s["miles_by_level"]["high"] == 10
    assert s["miles_by_level"]["severe"] == 10
    assert s["miles_by_level"]["unknown"] == 10
    assert s["avg_risk"] == pytest.approx(5 / 3, abs=1e-3)
    assert s["max_level"] == "severe"


def vals(no_travel=0, severe=0, high=0, avg=0.0, dur=3600):
    return {"no_travel_miles": no_travel, "severe_miles": severe, "high_miles": high, "avg_risk": avg, "duration_s": dur}


def test_recommendation_prefers_fewest_severe_miles_over_time():
    rec = recommend([
        {"id": "A", "values": vals(severe=30, dur=10 * 3600)},
        {"id": "B", "values": vals(severe=0, high=80, dur=14 * 3600)},
    ])
    assert rec["route_id"] == "B"
    assert rec["reasons"][0]["criterion"] == "severe_miles"


def test_no_travel_ranks_before_severe():
    rec = recommend([
        {"id": "A", "values": vals(no_travel=10, severe=0)},
        {"id": "B", "values": vals(no_travel=0, severe=40)},
    ])
    assert rec["route_id"] == "B"


def test_then_high_miles_then_average_then_time():
    assert recommend([
        {"id": "A", "values": vals(high=20, avg=0.1)},
        {"id": "B", "values": vals(high=5, avg=0.9)},
    ])["route_id"] == "B"
    assert recommend([
        {"id": "A", "values": vals(avg=0.6, dur=100)},
        {"id": "B", "values": vals(avg=0.2, dur=9000)},
    ])["route_id"] == "B"
    rec = recommend([
        {"id": "A", "values": vals(dur=9000)},
        {"id": "B", "values": vals(dur=8000)},
        {"id": "C", "values": vals(dur=8500)},
    ])
    assert rec["route_id"] == "B" and rec["ranking"] == ["B", "C", "A"]


def test_tolerance_ignores_rounding_noise():
    # 0.4 mi of Severe vs 0 mi is checkpoint-weighting noise; time decides.
    rec = recommend([
        {"id": "A", "values": vals(severe=0.4, dur=3600)},
        {"id": "B", "values": vals(severe=0.0, dur=7200)},
    ])
    assert rec["route_id"] == "A"


def test_status_flags():
    assert recommend([{"id": "A", "values": vals()}])["status"] == "ok"
    assert recommend([{"id": "A", "values": vals(severe=12)}])["status"] == "caution"
    assert recommend([{"id": "A", "values": vals(no_travel=12)}])["status"] == "no_travel"
