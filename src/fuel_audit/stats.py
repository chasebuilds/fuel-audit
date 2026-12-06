"""Medians, a least-squares slope and rounding that never returns negative zero.

Median and percentile use linear interpolation between the closest ranks (R type 7, NumPy's
default, Excel PERCENTILE.INC): for n sorted values the position is h = (n - 1) * p / 100 from
zero and the value is x[floor(h)] + (h - floor(h)) * (x[floor(h) + 1] - x[floor(h)]).
"""

from __future__ import annotations

import math
from collections.abc import Sequence


def percentile(values: Sequence[float], p: float) -> float:
    if not values:
        raise ValueError("percentile of no values")
    if not 0 <= p <= 100:
        raise ValueError(f"percentile {p} is outside 0 to 100")
    xs = sorted(values)
    h = (len(xs) - 1) * p / 100
    lo = math.floor(h)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (h - lo) * (xs[hi] - xs[lo])


def median(values: Sequence[float]) -> float:
    return percentile(values, 50)


def rnd(x: float, places: int = 1) -> float:
    """Round and never return negative zero."""
    v = round(x, places)
    return 0.0 if v == 0 else v


def slope(xs: Sequence[float], ys: Sequence[float]) -> float:
    """Ordinary least-squares slope of y on x; 0.0 when x does not vary."""
    if len(xs) != len(ys):
        raise ValueError("slope needs as many x values as y values")
    n = len(xs)
    if n < 2:
        return 0.0
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx


def pct(part: float, whole: float) -> float:
    """Percent to one decimal, 0.0 when there is nothing to divide by."""
    return rnd(100 * part / whole) if whole else 0.0
