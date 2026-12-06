"""Percentiles and small summaries.

Percentile method (documented and tested): linear interpolation between the closest ranks,
the same as R type 7, NumPy's default and Excel PERCENTILE.INC. For n sorted values and a
percentile p (0 to 100), the position is h = (n - 1) * p / 100 counted from zero, and the
result is x[floor(h)] + (h - floor(h)) * (x[floor(h) + 1] - x[floor(h)]). One value is its own
percentile at every p. Nothing is rounded here; reports round to one decimal.

Small groups: a percentile of fewer than min_n values is suppressed (None), because a 90th
percentile of a handful of calls is mostly noise. The count n is always reported.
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


def r1(x: float) -> float:
    """Round to one decimal and never return negative zero."""
    v = round(x, 1)
    return 0.0 if v == 0 else v


def summary(values: Sequence[float], p: float = 90, min_n: int = 1) -> dict[str, float | None]:
    """n, median and the p-th percentile (one decimal); percentiles are None under min_n."""
    n = len(values)
    if n == 0 or n < min_n:
        return {"n": n, "median": None, "p": None}
    return {"n": n, "median": r1(median(values)), "p": r1(percentile(values, p))}


def pct(part: int, whole: int) -> float:
    """Percent to one decimal, 0.0 when there is nothing to divide by."""
    return r1(100 * part / whole) if whole else 0.0
