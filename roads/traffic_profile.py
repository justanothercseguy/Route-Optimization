"""Time-of-day traffic profiles per road class (time-dependent travel times).

Every road gets a travel-time multiplier that depends on the clock: e.g. main roads are
~1.8x slower in the evening rush. The solver then uses the travel time for the time the
scooter actually drives a road (see Instance::arrive in the C++ solver).

IMPORTANT: the numbers below are ASSUMED starting defaults for a typical city (morning,
lunch and evening peaks in local time), not measurements of any one place. They are refined by:
  - learned speeds from your drivers' real times, kept per road AND per hour of day
    (roads/conditions.py), and
  - the optional live-traffic plug-in (roads/traffic.py, TomTom/HERE free tier).
Edit DEFAULT_PROFILE or set TRAFFIC_PROFILE_FILE to a JSON file with the same shape.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

# road class -> list of (start "HH:MM", end "HH:MM", travel-time multiplier); others = 1.0
DEFAULT_PROFILE: dict[str, list[tuple[str, str, float]]] = {
    "major": [("08:30", "11:00", 1.7), ("13:00", "14:30", 1.25), ("17:00", "21:00", 1.9),
              ("22:30", "23:59", 0.85), ("00:00", "06:00", 0.8)],
    "secondary": [("08:30", "11:00", 1.5), ("13:00", "14:30", 1.15), ("17:00", "21:00", 1.6),
                  ("00:00", "06:00", 0.85)],
    "local": [("08:30", "11:00", 1.15), ("17:00", "21:00", 1.2)],
}
CITY_CLASS = "secondary"  # used when there is no road map (straight-line mode)

_HIGHWAY_CLASS = {
    "motorway": "major", "motorway_link": "major", "trunk": "major", "trunk_link": "major",
    "primary": "major", "primary_link": "major",
    "secondary": "secondary", "secondary_link": "secondary", "tertiary": "secondary",
    "tertiary_link": "secondary",
}


def road_class(highway) -> str:
    """OSM highway tag (string or list) -> major / secondary / local."""
    if isinstance(highway, list):
        highway = highway[0] if highway else ""
    return _HIGHWAY_CLASS.get(str(highway), "local")


def _to_min(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def load_profile() -> dict[str, list[tuple[int, int, float]]]:
    path = os.environ.get("TRAFFIC_PROFILE_FILE")
    raw = json.loads(Path(path).read_text()) if path and Path(path).exists() else DEFAULT_PROFILE
    return {cls: [(_to_min(a), _to_min(b), float(f)) for a, b, f in rows] for cls, rows in raw.items()}


PROFILE = load_profile()


def multiplier(cls: str, minute_of_day: float) -> float:
    m = minute_of_day % 1440
    for a, b, f in PROFILE.get(cls, []):
        if a <= m < b:
            return f
    return 1.0


def breakpoints(day_start_min: float, day_end_min: float, extra_hourly: bool = False) -> list[float]:
    """Clock minutes inside [start, end) where any class's multiplier changes (plus the
    start itself, and every full hour if per-hour learned speeds exist). Slots between
    consecutive breakpoints have constant speeds, so we only need one matrix per slot."""
    pts = {day_start_min}
    for rows in PROFILE.values():
        for a, b, _ in rows:
            for x in (a, b):
                for base in (0, 1440):  # plans may run past midnight
                    if day_start_min < x + base < day_end_min:
                        pts.add(x + base)
    if extra_hourly:
        h = (int(day_start_min) // 60 + 1) * 60
        while h < day_end_min:
            pts.add(h)
            h += 60
    return sorted(pts)
