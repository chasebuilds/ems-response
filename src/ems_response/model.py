"""Plain data classes: one response row, one finding, one unit period and one zone."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from ems_response.rules import RULES

# The CAD steps in the order they happen. Call-taking steps belong to the incident; the unit
# steps belong to one unit's response to it.
CALL_STEPS = ("received", "answered", "dispatched")
UNIT_STEPS = ("dispatched", "en_route", "on_scene", "patient_contact", "transport",
              "at_hospital", "clear")
TIME_FIELDS = ("received", "answered", "dispatched", "en_route", "on_scene", "patient_contact",
               "transport", "at_hospital", "clear")
COLUMNS = ("incident", "unit", "priority", "zone", "density", *TIME_FIELDS, "mutual_aid",
           "cancelled", "cancel_reason")
UNIT_COLUMNS = ("unit", "type", "station", "zone", "on_duty", "start", "end")
ZONE_COLUMNS = ("zone", "name", "density")
MUTUAL_AID = ("", "given", "received")


@dataclass(frozen=True)
class Issue:
    rule: str
    line: int
    incident: str
    field: str
    text: str

    @property
    def severity(self) -> str:
        return RULES[self.rule].severity


@dataclass
class Row:
    """One unit's response to one incident, as read from the CAD export."""

    line: int
    incident: str
    unit: str
    priority: int | None
    zone: str
    density: str
    mutual_aid: str
    cancelled: bool
    cancel_reason: str
    raw: dict[str, str]
    times: dict[str, datetime | None] = field(default_factory=dict)
    unreadable: set[str] = field(default_factory=set)
    midnight_fixed: bool = False

    def time(self, name: str) -> datetime | None:
        return self.times.get(name)

    def blank(self, name: str) -> bool:
        return not self.raw.get(name, "").strip()


@dataclass(frozen=True)
class UnitPeriod:
    """A unit at one station for a span of dates. A moved unit has one period per station."""

    unit: str
    type: str
    station: str
    zone: str
    on_duty: tuple[int, int] | None  # minutes of day, end exclusive; None = outside agency
    start: date | None
    end: date | None  # inclusive

    def covers(self, day: date) -> bool:
        return (self.start is None or day >= self.start) and (self.end is None or day <= self.end)

    @property
    def outside(self) -> bool:
        return self.on_duty is None

    def duty_minutes(self, hour: int) -> int:
        """Minutes of clock hour `hour` this unit is on duty on one day."""
        if self.on_duty is None:
            return 0
        a, b = self.on_duty
        lo, hi = hour * 60, hour * 60 + 60
        spans = [(a, b)] if a < b else [(a, 1440), (0, b)]
        return sum(max(0, min(hi, e) - max(lo, s)) for s, e in spans)


@dataclass(frozen=True)
class Zone:
    zone: str
    name: str
    density: str
