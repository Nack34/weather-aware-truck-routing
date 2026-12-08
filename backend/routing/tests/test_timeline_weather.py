from datetime import datetime, timedelta, timezone

import pytest

from routing.services import timeline
from routing.services.weather import HourlySeries

H = 3600


@pytest.mark.parametrize(
    "drive_h, clock_h",
    [
        (0, 0),
        (5, 5),
        (8, 8),  # break starts right after 8 h
        (9, 9.5),
        (11, 11.5),  # end of shift: 30-min break taken, rest not yet
        (12, 22.5),  # 11 + 0.5 + 10 rest + 1
        (19, 29.5),  # 8 h into the second shift
        (20, 31.0),
        (22, 33.0),
        (23, 44.0),
    ],
)
def test_clock_offset_with_hos(drive_h, clock_h):
    assert timeline.clock_offset(drive_h * H) == pytest.approx(clock_h * H)


def test_clock_offset_without_hos():
    assert timeline.clock_offset(30 * H, hos=False) == 30 * H


@pytest.mark.parametrize("drive_h", [0.5, 7.9, 8.6, 10, 12, 19.2, 25])
def test_drive_at_clock_inverts_clock_offset(drive_h):
    clock = timeline.clock_offset(drive_h * H)
    drive, stop = timeline.drive_at_clock(clock, 40 * H)
    assert drive == pytest.approx(drive_h * H)


def test_drive_at_clock_reports_stops():
    assert timeline.drive_at_clock(8.2 * H, 40 * H) == (8 * H, "break")
    assert timeline.drive_at_clock(15 * H, 40 * H) == (11 * H, "rest")
    assert timeline.drive_at_clock(100 * H, 5 * H) == (5 * H, None)


def test_stops_list():
    kinds = [(s["kind"], s["drive_s"] / H) for s in timeline.stops(20 * H)]
    assert kinds == [("break", 8), ("rest", 11), ("break", 19)]
    assert timeline.stops(7 * H) == []


def _series():
    start = datetime(2026, 1, 1, 0, tzinfo=timezone.utc)
    return start, HourlySeries(
        start=start,
        wind=[10.0, 20.0, 30.0],
        gust=[15.0, 25.0, 35.0],
        rain=[0.0, 0.2, 0.6],  # value at index k = total over hour (k-1, k]
        snow=[0.0, 0.0, 0.0],
        code=[0, 61, 63],
    )


def test_weather_sampling_interpolates_wind_and_buckets_precip():
    start, s = _series()
    c = s.at(start + timedelta(minutes=30))
    assert c.wind_mph == pytest.approx(15.0)
    assert c.rain_in_hr == 0.2  # 00:30 lies in the hour ending 01:00
    c = s.at(start + timedelta(hours=1, minutes=15))
    assert c.wind_mph == pytest.approx(22.5)
    assert c.rain_in_hr == 0.6


def test_weather_sampling_outside_window_is_unknown():
    start, s = _series()
    assert s.at(start - timedelta(minutes=1)) is None
    assert s.at(start + timedelta(hours=3)) is None
