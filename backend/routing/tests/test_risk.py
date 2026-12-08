import pytest

from routing.services.risk import (
    Conditions,
    RiskLevel as L,
    assess,
    rain_level,
    snow_level,
    wind_level,
    wind_level_for_load,
)


@pytest.mark.parametrize(
    "mph, expected",
    [
        (0, L.LOW), (24.9, L.LOW),
        (25, L.MODERATE), (34.9, L.MODERATE),
        (35, L.HIGH), (44.9, L.HIGH),
        (45, L.SEVERE), (54.9, L.SEVERE),
        (55, L.NO_TRAVEL), (80, L.NO_TRAVEL),
    ],
)
def test_wind_bands(mph, expected):
    assert wind_level(mph) == expected


@pytest.mark.parametrize(
    "inches, expected",
    [
        (0, L.LOW), (0.099, L.LOW),
        (0.10, L.MODERATE), (0.249, L.MODERATE),
        (0.25, L.HIGH), (0.499, L.HIGH),
        (0.50, L.SEVERE), (1.00, L.SEVERE),  # ">1.00" is No Travel, so 1.00 itself is Severe
        (1.001, L.NO_TRAVEL),
    ],
)
def test_rain_bands(inches, expected):
    assert rain_level(inches) == expected


@pytest.mark.parametrize(
    "inches, expected",
    [
        (0, L.LOW), (0.49, L.LOW),
        (0.5, L.MODERATE), (0.99, L.MODERATE),
        (1.0, L.HIGH), (1.99, L.HIGH),
        (2.0, L.SEVERE), (3.0, L.SEVERE),
        (3.01, L.NO_TRAVEL),
    ],
)
def test_snow_bands(inches, expected):
    assert snow_level(inches) == expected


@pytest.mark.parametrize(
    "mph, load, expected",
    [
        # >=55 mph: No Travel for any load
        (55, 0, L.NO_TRAVEL),
        (60, 10_000, L.NO_TRAVEL),
        # 45–54 mph: No Travel only above 30,000 lb
        (45, 30_000, L.SEVERE),
        (45, 30_001, L.NO_TRAVEL),
        (54.9, 45_000, L.NO_TRAVEL),
        # 35–44 mph: Severe only above 40,000 lb
        (35, 40_000, L.HIGH),
        (35, 40_001, L.SEVERE),
        (44.9, 80_000, L.SEVERE),
        # below 35 mph the load doesn't matter
        (34.9, 80_000, L.MODERATE),
        (10, 80_000, L.LOW),
    ],
)
def test_load_rules(mph, load, expected):
    assert wind_level_for_load(mph, load)[0] == expected


def test_overall_is_worst_factor_and_reports_drivers():
    a = assess(Conditions(wind_mph=30, rain_in_hr=0.3, snow_in_hr=0.0), load_lb=10_000)
    assert a.level == L.HIGH
    assert a.drivers == ("rain",)
    assert (a.wind, a.rain, a.snow) == (L.MODERATE, L.HIGH, L.LOW)


def test_load_rule_is_reported():
    a = assess(Conditions(wind_mph=40, rain_in_hr=0, snow_in_hr=0), load_lb=42_000)
    assert a.level == L.SEVERE
    assert a.drivers == ("wind",)
    assert "40,000" in a.load_rule


def test_calm_weather_is_low_with_no_drivers():
    a = assess(Conditions(wind_mph=5, rain_in_hr=0, snow_in_hr=0), load_lb=80_000)
    assert a.level == L.LOW and a.drivers == ()
