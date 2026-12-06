"""The local policy: shift hours, distances, tolerances and the story finder, read from TOML.

Every number here is an example a made-up fleet might choose. None comes from a standard, and a
transaction outside one of them is a pattern to review, not a conclusion.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fuel_audit.timeparse import ParseError, parse_clock

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

POLICY_TOML = """\
# fuel-audit policy. These are LOCAL POLICY EXAMPLES for Synthetic Fleet Co. (fictional).
# Every number is a choice a fleet might make, not a standard. A transaction outside one of
# them is a pattern to review, never a conclusion. Edit them to match your own fleet.

[policy]
name = "Example fleet fuel policy"
# Fills are expected inside shift hours (wall clock at the pump) on working days (FA004).
shift_start = "06:00"
shift_end = "19:00"
weekend_days = ["Sat", "Sun"]
# Gallons above the tank size by more than this percent (FA001).
tank_tolerance_pct = 5
# A fill of more than close_fill_gallons within close_fill_miles telematics miles of the
# vehicle's previous fill (FA002).
close_fill_miles = 30
close_fill_gallons = 5
# MPG is measured over this many fills (FA003); see the README for the method.
mpg_window_fills = 3
# A merchant this far from base AND this far outside the day's route box (FA005).
far_from_base_miles = 40
route_margin_miles = 10
# Same card, same merchant, same amount within this many minutes (FA007).
duplicate_minutes = 10
# Odometer entry outside the day's telematics start to end by more than this (FA008).
odometer_tolerance_miles = 25
# Price per gallon above the median of the same grade, the same day, within price_area_miles,
# by more than price_above_median_pct, when at least price_min_n other fills compare (FA010).
price_area_miles = 30
price_above_median_pct = 12
price_min_n = 3
# Amount may differ from gallons times unit price by this many dollars of rounding (DQ005).
amount_tolerance = 0.02
# Story finder: the fewest scored MPG windows a vehicle needs, the smallest fall in MPG (first
# third of its windows against the last third, percent), and the fewest over-capacity fills on
# one card worth naming.
story_min_windows = 8
story_min_drop_pct = 15
story_min_card_fills = 3
"""


class PolicyError(ValueError):
    """The policy file is unreadable or inconsistent."""


@dataclass(frozen=True)
class Policy:
    name: str
    shift_start: int
    shift_end: int
    weekend_days: tuple[int, ...]
    tank_tolerance_pct: float
    close_fill_miles: float
    close_fill_gallons: float
    mpg_window_fills: int
    far_from_base_miles: float
    route_margin_miles: float
    duplicate_minutes: float
    odometer_tolerance_miles: float
    price_area_miles: float
    price_above_median_pct: float
    price_min_n: int
    amount_tolerance: float
    story_min_windows: int
    story_min_drop_pct: float
    story_min_card_fills: int

    def on_shift(self, weekday: int, minute: int) -> bool:
        return weekday not in self.weekend_days and self.shift_start <= minute < self.shift_end


def _num(t: dict[str, Any], key: str, default: float, lo: float = 0.0) -> float:
    v = t.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < lo:
        raise PolicyError(f"policy.{key} must be a number of at least {lo:g}")
    return float(v)


def _int(t: dict[str, Any], key: str, default: int, lo: int = 1) -> int:
    v = t.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int) or v < lo:
        raise PolicyError(f"policy.{key} must be a whole number of at least {lo}")
    return v


def _clock(t: dict[str, Any], key: str, default: str) -> int:
    v = t.get(key, default)
    if not isinstance(v, str):
        raise PolicyError(f"policy.{key} must be a clock time such as \"06:00\"")
    try:
        return parse_clock(v)
    except ParseError as e:
        raise PolicyError(f"policy.{key}: {e}") from e


def parse_policy(data: dict[str, Any]) -> Policy:
    pol = data.get("policy", {})
    if not isinstance(pol, dict):
        raise PolicyError("[policy] must be a table")
    start, end = _clock(pol, "shift_start", "06:00"), _clock(pol, "shift_end", "19:00")
    if start >= end:
        raise PolicyError("policy.shift_start must be before shift_end")
    days = pol.get("weekend_days", ["Sat", "Sun"])
    if not isinstance(days, list) or not all(isinstance(d, str) for d in days):
        raise PolicyError("policy.weekend_days must be a list of day names such as \"Sat\"")
    weekend = []
    for d in days:
        name = d.strip()[:3].title()
        if name not in DAY_NAMES:
            raise PolicyError(f"policy.weekend_days: {d!r} is not a day name")
        weekend.append(DAY_NAMES.index(name))
    if len(set(weekend)) != len(weekend):
        raise PolicyError("policy.weekend_days has a duplicate")
    if len(weekend) == 7:
        raise PolicyError("policy.weekend_days cannot be every day")
    return Policy(
        name=str(pol.get("name", "local policy")), shift_start=start, shift_end=end,
        weekend_days=tuple(sorted(weekend)),
        tank_tolerance_pct=_num(pol, "tank_tolerance_pct", 5),
        close_fill_miles=_num(pol, "close_fill_miles", 30, 0.1),
        close_fill_gallons=_num(pol, "close_fill_gallons", 5),
        mpg_window_fills=_int(pol, "mpg_window_fills", 3),
        far_from_base_miles=_num(pol, "far_from_base_miles", 40, 0.1),
        route_margin_miles=_num(pol, "route_margin_miles", 10),
        duplicate_minutes=_num(pol, "duplicate_minutes", 10, 0.1),
        odometer_tolerance_miles=_num(pol, "odometer_tolerance_miles", 25),
        price_area_miles=_num(pol, "price_area_miles", 30, 0.1),
        price_above_median_pct=_num(pol, "price_above_median_pct", 12, 0.1),
        price_min_n=_int(pol, "price_min_n", 3),
        amount_tolerance=_num(pol, "amount_tolerance", 0.02),
        story_min_windows=_int(pol, "story_min_windows", 8, 2),
        story_min_drop_pct=_num(pol, "story_min_drop_pct", 15, 0.1),
        story_min_card_fills=_int(pol, "story_min_card_fills", 3))


def load_policy_text(text: str) -> Policy:
    try:
        return parse_policy(tomllib.loads(text))
    except tomllib.TOMLDecodeError as e:
        raise PolicyError(f"policy is not valid TOML: {e}") from e


def load_policy(path: str | Path | None) -> Policy:
    if path is None:
        return default_policy()
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise PolicyError(f"cannot read policy {path}: {e}") from e
    return load_policy_text(text)


def default_policy() -> Policy:
    return load_policy_text(POLICY_TOML)
