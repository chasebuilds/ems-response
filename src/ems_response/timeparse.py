"""Strict timestamp parsing: YYYY-MM-DD, T or space, HH:MM, optional :SS. No time zones."""

from __future__ import annotations

import re
from datetime import datetime

_RX = re.compile(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?")


class ParseError(ValueError):
    """The text is not a timestamp this tool reads."""


def parse_timestamp(text: str) -> datetime:
    m = _RX.fullmatch(text.strip())
    if not m:
        raise ParseError(f"{text!r} is not YYYY-MM-DDTHH:MM:SS")
    y, mo, d, h, mi, s = (int(g) if g else 0 for g in m.groups())
    try:
        return datetime(y, mo, d, h, mi, s)
    except ValueError as e:
        raise ParseError(f"{text!r} is not a real date and time") from e


def fmt(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%S")
