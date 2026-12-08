"""Weather risk classification, exactly as specified in the assessment.

Condition thresholds (per checkpoint)::

    Condition  Low        Moderate    High       Severe     No Travel
    Wind       <25 mph    25–34       35–44      45–54      >=55 mph
    Rain       <0.10 in/h 0.10–0.25   0.25–0.50  0.50–1.00  >1.00
    Snow       <0.5 in/h  0.5–1.0     1.0–2.0    2.0–3.0    >3.0

Boundary interpretation (the table's ranges share endpoints, so we fix one):

* Wind uses the integer bands literally on a continuous value: a band starts at
  its lower bound (25.0 is Moderate, 34.9 is Moderate, 35.0 is High). ">=55" is
  No Travel, as written.
* Rain / snow: a shared endpoint belongs to the *higher* band (0.25 in/h is
  High), except the No Travel column, which the table writes as a strict ">", so
  exactly 1.00 in/h rain (3.0 in/h snow) is still Severe.

Load rules (applied on top of the wind band)::

    wind >= 55 mph                       -> No Travel for any load
    wind 45–54 mph and load > 30,000 lb  -> No Travel
    wind 35–44 mph and load > 40,000 lb  -> Severe

A checkpoint's overall level is the worst of its wind, rain and snow levels.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return {0: "Low", 1: "Moderate", 2: "High", 3: "Severe", 4: "No Travel"}[int(self)]

    @property
    def key(self) -> str:
        return self.name.lower()


# Band lower bounds for Moderate, High, Severe, No Travel.
WIND_BANDS_MPH = (25.0, 35.0, 45.0, 55.0)
RAIN_BANDS_IN_HR = (0.10, 0.25, 0.50, 1.00)
SNOW_BANDS_IN_HR = (0.5, 1.0, 2.0, 3.0)

LOAD_NO_TRAVEL_LB = 30_000  # with wind in the Severe band (45–54 mph)
LOAD_SEVERE_LB = 40_000  # with wind in the High band (35–44 mph)


def _band(value: float, bands: tuple[float, float, float, float], strict_top: bool) -> RiskLevel:
    moderate, high, severe, no_travel = bands
    if value is None or value != value:  # None / NaN -> treated as no data upstream
        raise ValueError("value required")
    if (value > no_travel) if strict_top else (value >= no_travel):
        return RiskLevel.NO_TRAVEL
    if value >= severe:
        return RiskLevel.SEVERE
    if value >= high:
        return RiskLevel.HIGH
    if value >= moderate:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def wind_level(wind_mph: float) -> RiskLevel:
    return _band(wind_mph, WIND_BANDS_MPH, strict_top=False)


def rain_level(rain_in_hr: float) -> RiskLevel:
    return _band(rain_in_hr, RAIN_BANDS_IN_HR, strict_top=True)


def snow_level(snow_in_hr: float) -> RiskLevel:
    return _band(snow_in_hr, SNOW_BANDS_IN_HR, strict_top=True)


def wind_level_for_load(wind_mph: float, load_lb: float) -> tuple[RiskLevel, str | None]:
    """Wind level after load rules. Returns (level, load-rule note or None)."""
    base = wind_level(wind_mph)
    if base == RiskLevel.SEVERE and load_lb > LOAD_NO_TRAVEL_LB:
        return RiskLevel.NO_TRAVEL, "Wind 45–54 mph with load > 30,000 lb → No Travel"
    if base == RiskLevel.HIGH and load_lb > LOAD_SEVERE_LB:
        return RiskLevel.SEVERE, "Wind 35–44 mph with load > 40,000 lb → Severe"
    return base, None


@dataclass(frozen=True)
class Conditions:
    wind_mph: float
    rain_in_hr: float
    snow_in_hr: float
    gust_mph: float | None = None
    weather_code: int | None = None


@dataclass(frozen=True)
class RiskAssessment:
    level: RiskLevel
    wind: RiskLevel
    rain: RiskLevel
    snow: RiskLevel
    drivers: tuple[str, ...] = field(default_factory=tuple)  # factors at the overall level
    load_rule: str | None = None

    def as_dict(self) -> dict:
        return {
            "level": self.level.key,
            "level_label": self.level.label,
            "score": int(self.level),
            "factors": {"wind": self.wind.key, "rain": self.rain.key, "snow": self.snow.key},
            "drivers": list(self.drivers),
            "load_rule": self.load_rule,
        }


def assess(conditions: Conditions, load_lb: float) -> RiskAssessment:
    wind, load_rule = wind_level_for_load(conditions.wind_mph, load_lb)
    rain = rain_level(conditions.rain_in_hr)
    snow = snow_level(conditions.snow_in_hr)
    overall = max(wind, rain, snow)
    drivers = tuple(
        name for name, lvl in (("wind", wind), ("rain", rain), ("snow", snow)) if lvl == overall and overall > 0
    )
    return RiskAssessment(overall, wind, rain, snow, drivers, load_rule)


def risk_score(conditions: Conditions, load_lb: float) -> int:
    """Fast path used for the heatmap grid (thousands of evaluations)."""
    return int(assess(conditions, load_lb).level)
