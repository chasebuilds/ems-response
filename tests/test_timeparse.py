from datetime import datetime

import pytest

from ems_response.timeparse import ParseError, fmt, parse_timestamp


@pytest.mark.parametrize("text,want", [
    ("2026-01-06T08:00:05", datetime(2026, 1, 6, 8, 0, 5)),
    ("2026-01-06 08:00", datetime(2026, 1, 6, 8, 0)),
    (" 2026-01-06T23:59:59 ", datetime(2026, 1, 6, 23, 59, 59)),
])
def test_reads(text, want):
    assert parse_timestamp(text) == want


@pytest.mark.parametrize("text", ["25:61", "2026-02-30T09:00", "2026-01-06", "yesterday",
                                  "2026-01-06T08:00+01:00", "", "2026-13-01T00:00"])
def test_rejects(text):
    with pytest.raises(ParseError):
        parse_timestamp(text)


def test_fmt_keeps_seconds():
    assert fmt(datetime(2026, 1, 6, 8, 0, 5)) == "2026-01-06T08:00:05"


def test_round_trip():
    t = datetime(2026, 3, 1, 0, 0, 1)
    assert parse_timestamp(fmt(t)) == t
