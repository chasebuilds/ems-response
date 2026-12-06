import math

import pytest

from ems_response.stats import median, pct, percentile, r1, summary


def test_single_value_is_every_percentile():
    for p in (0, 10, 50, 90, 100):
        assert percentile([7.0], p) == 7.0


def test_r7_known_values():
    xs = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert percentile(xs, 90) == pytest.approx(9.1)
    assert percentile(xs, 50) == pytest.approx(5.5)
    assert percentile(xs, 0) == 1 and percentile(xs, 100) == 10


@pytest.mark.parametrize("p,want", [(25, 3.25), (75, 7.75), (95, 9.55), (10, 1.9)])
def test_r7_matches_numpy_default(p, want):
    assert percentile(list(range(1, 11)), p) == pytest.approx(want)


def test_unsorted_input_is_sorted():
    assert percentile([5, 1, 3], 50) == 3


def test_empty_raises():
    with pytest.raises(ValueError):
        percentile([], 50)


@pytest.mark.parametrize("p", [-1, 100.5, 200])
def test_out_of_range_raises(p):
    with pytest.raises(ValueError):
        percentile([1, 2], p)


def test_median_even():
    assert median([1, 2, 3, 4]) == 2.5


def test_summary_suppresses_under_min_n():
    s = summary([1.0] * 9, 90, 10)
    assert s == {"n": 9, "median": None, "p": None}


def test_summary_at_min_n_reports():
    s = summary(list(range(10)), 90, 10)
    assert s["n"] == 10 and s["p"] == 8.1 and s["median"] == 4.5


def test_summary_empty():
    assert summary([], 90, 1) == {"n": 0, "median": None, "p": None}


def test_summary_always_reports_n():
    for k in range(0, 15):
        assert summary([1.0] * k, 90, 10)["n"] == k


@pytest.mark.parametrize("x", [-0.0, -0.04, 0.04, -0.049])
def test_r1_never_negative_zero(x):
    v = r1(x)
    assert v == 0 and math.copysign(1, v) == 1


def test_r1_rounds():
    assert r1(1.26) == 1.3 and r1(-1.26) == -1.3


def test_pct():
    assert pct(1, 3) == 33.3 and pct(0, 0) == 0.0 and pct(2, 2) == 100.0
