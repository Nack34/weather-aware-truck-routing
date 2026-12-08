"""Driving time → wall-clock time, including FMCSA Hours-of-Service breaks.

A truck can't drive a 20-hour route in 20 hours, so checkpoint ETAs (and hence
the forecast hour used for each checkpoint) must include mandatory stops.
Simplified property-carrier rules, assuming the driver starts fresh:

* 30-minute break after 8 cumulative hours of driving;
* 10 consecutive hours off duty after 11 hours of driving (starts a new shift).

Each 11-hour shift + 30-minute break fits inside the 14-hour on-duty window, so
that limit never binds in this model. HOS can be switched off per request.
"""

from __future__ import annotations

import math

H = 3600.0
DRIVE_LIMIT_S = 11 * H
BREAK_AFTER_S = 8 * H
BREAK_S = 0.5 * H
REST_S = 10 * H


def clock_offset(drive_s: float, hos: bool = True) -> float:
    """Elapsed wall-clock seconds when the truck has accumulated `drive_s` of driving."""
    if not hos or drive_s <= 0:
        return max(0.0, drive_s)
    shifts_done = math.ceil(drive_s / DRIVE_LIMIT_S) - 1
    within = drive_s - shifts_done * DRIVE_LIMIT_S
    offset = shifts_done * (BREAK_S + REST_S)
    if within > BREAK_AFTER_S:
        offset += BREAK_S
    return drive_s + offset


def drive_at_clock(clock_s: float, total_drive_s: float, hos: bool = True) -> tuple[float, str | None]:
    """Inverse of clock_offset: driving seconds done at wall-clock `clock_s`.

    Returns (drive_s, stop_kind) where stop_kind is "break"/"rest" while stopped.
    """
    if clock_s <= 0:
        return 0.0, None
    if not hos:
        return min(clock_s, total_drive_s), None
    shift_cycle = DRIVE_LIMIT_S + BREAK_S + REST_S
    k = int(clock_s // shift_cycle)
    t = clock_s - k * shift_cycle
    base = k * DRIVE_LIMIT_S
    if t < BREAK_AFTER_S:
        drive, stop = base + t, None
    elif t < BREAK_AFTER_S + BREAK_S:
        drive, stop = base + BREAK_AFTER_S, "break"
    elif t < DRIVE_LIMIT_S + BREAK_S:
        drive, stop = base + t - BREAK_S, None
    else:
        drive, stop = base + DRIVE_LIMIT_S, "rest"
    if drive >= total_drive_s:
        return total_drive_s, None
    return drive, stop


def stops(total_drive_s: float, hos: bool = True) -> list[dict]:
    """Mandatory stops on a trip of `total_drive_s` driving seconds."""
    if not hos:
        return []
    out = []
    k = 0
    while True:
        brk = k * DRIVE_LIMIT_S + BREAK_AFTER_S
        rest = (k + 1) * DRIVE_LIMIT_S
        if brk >= total_drive_s:
            break
        out.append({"kind": "break", "drive_s": brk, "duration_s": BREAK_S})
        if rest >= total_drive_s:
            break
        out.append({"kind": "rest", "drive_s": rest, "duration_s": REST_S})
        k += 1
    for s in out:
        s["clock_s"] = clock_offset(s["drive_s"], hos)  # time the stop begins
    return out
