"""Read the incidents, units and zones CSVs and run every data-quality check."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from ems_response.model import (
    CALL_STEPS,
    MUTUAL_AID,
    TIME_FIELDS,
    UNIT_COLUMNS,
    UNIT_STEPS,
    ZONE_COLUMNS,
    Issue,
    Row,
    UnitPeriod,
    Zone,
)
from ems_response.policy import Policy
from ems_response.rules import NON_BLOCKING
from ems_response.timeparse import ParseError, parse_timestamp

REQUIRED_COLUMNS = ("incident", "unit", "priority", "zone", "density", "received", "answered",
                    "dispatched", "en_route", "on_scene", "clear")
ALWAYS_REQUIRED = ("received", "answered", "dispatched", "clear")
UNIT_TYPES = ("ALS", "BLS")


class InputError(ValueError):
    """A file cannot be read as the table it should be."""


@dataclass
class Dataset:
    rows: list[Row]
    issues: list[Issue]
    units: dict[str, list[UnitPeriod]] = field(default_factory=dict)
    zones: dict[str, Zone] = field(default_factory=dict)

    @property
    def blocked(self) -> set[int]:
        """Lines with an error finding: they leave the analysis."""
        return {i.line for i in self.issues if i.rule not in NON_BLOCKING}


def _table(text: str, required: tuple[str, ...], what: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿"), newline=""))
    names = [n.strip().lower() for n in reader.fieldnames or []]
    missing = [c for c in required if c not in names]
    if missing:
        raise InputError(f"{what}: missing column(s): " + ", ".join(missing))
    reader.fieldnames = names
    return [{k: (v or "").strip() for k, v in r.items() if k is not None} for r in reader]


def _read(path: str | Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise InputError(f"cannot read {path}: {e}") from e


def parse_zones(text: str, policy: Policy) -> dict[str, Zone]:
    out: dict[str, Zone] = {}
    for n, r in enumerate(_table(text, ZONE_COLUMNS, "zones"), start=2):
        z = r["zone"].upper()
        if not z:
            raise InputError(f"zones line {n}: zone is blank")
        if z in out:
            raise InputError(f"zones line {n}: zone {z} is listed twice")
        d = r["density"].lower()
        if d not in policy.densities:
            raise InputError(f"zones line {n}: density {r['density']!r} is not in the policy")
        out[z] = Zone(z, r["name"] or z, d)
    return out


def _clock(text: str, where: str) -> int:
    try:
        h, m = (int(x) for x in text.split(":"))
    except ValueError as e:
        raise InputError(f"{where}: bad clock time {text!r}, want HH:MM") from e
    if not (0 <= h <= 24 and 0 <= m < 60) or (h == 24 and m):
        raise InputError(f"{where}: bad clock time {text!r}")
    return h * 60 + m


def _day(text: str, where: str) -> date | None:
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as e:
        raise InputError(f"{where}: {text!r} is not a YYYY-MM-DD date") from e


def parse_units(text: str) -> dict[str, list[UnitPeriod]]:
    """One row per unit and station period. A blank on_duty marks an outside (mutual aid) unit."""
    out: dict[str, list[UnitPeriod]] = {}
    for n, r in enumerate(_table(text, UNIT_COLUMNS, "units"), start=2):
        where = f"units line {n}"
        u = r["unit"].upper()
        if not u:
            raise InputError(f"{where}: unit is blank")
        t = r["type"].upper()
        if t not in UNIT_TYPES:
            raise InputError(f"{where}: type {r['type']!r} is not ALS or BLS")
        duty = None
        if r["on_duty"]:
            if r["on_duty"].count("-") != 1:
                raise InputError(f"{where}: on_duty must look like 07:00-19:00")
            a, b = r["on_duty"].split("-")
            duty = (_clock(a.strip(), where), _clock(b.strip(), where))
        start, end = _day(r["start"], where), _day(r["end"], where)
        if start and end and end < start:
            raise InputError(f"{where}: end is before start")
        p = UnitPeriod(u, t, r["station"], r["zone"].upper(), duty, start, end)
        for q in out.get(u, []):
            a0, a1 = q.start or date.min, q.end or date.max
            b0, b1 = p.start or date.min, p.end or date.max
            if a0 <= b1 and b0 <= a1:
                raise InputError(f"{where}: unit {u} has two periods that overlap")
        out.setdefault(u, []).append(p)
    for periods in out.values():
        periods.sort(key=lambda q: q.start or date.min)
    return out


def period_on(units: dict[str, list[UnitPeriod]], unit: str, day: date) -> UnitPeriod | None:
    return next((p for p in units.get(unit, []) if p.covers(day)), None)


def _parse_row(raw: dict[str, str], line: int, policy: Policy, issues: list[Issue]) -> Row:
    inc = raw.get("incident", "")

    def flag(rule: str, fld: str, text: str) -> None:
        issues.append(Issue(rule, line, inc, fld, text))

    if not inc:
        flag("ER010", "incident", "incident id is blank")
    pr_raw = raw.get("priority", "")
    priority = int(pr_raw) if pr_raw.isdigit() and int(pr_raw) in policy.priorities else None
    if priority is None:
        flag("ER010", "priority", f"priority {pr_raw!r} is not one of the policy priorities")
    density = raw.get("density", "").lower()
    if density not in policy.densities:
        flag("ER010", "density", f"density {raw.get('density', '')!r} is not in the policy")
    ma = raw.get("mutual_aid", "").lower()
    if ma not in MUTUAL_AID:
        flag("ER010", "mutual_aid", f"mutual aid {raw.get('mutual_aid', '')!r} is not blank, "
             "given or received")
    canc = raw.get("cancelled", "").upper()
    if canc not in ("", "Y", "N"):
        flag("ER010", "cancelled", f"cancelled flag {raw.get('cancelled', '')!r} is not Y or N")
    row = Row(line, inc, raw.get("unit", "").upper(), priority, raw.get("zone", "").upper(),
              density, ma if ma in MUTUAL_AID else "", canc == "Y",
              raw.get("cancel_reason", ""), raw)
    for name in TIME_FIELDS:
        text = raw.get(name, "")
        row.times[name] = None
        if not text:
            continue
        try:
            row.times[name] = parse_timestamp(text)
        except ParseError as e:
            row.unreadable.add(name)
            flag("ER010", name, str(e))
    return row


def _fix_midnight(row: Row, policy: Policy) -> str | None:
    """Move a step one day forward when the export stamped it with the previous date.

    A step that is earlier than the step before it, where adding one day leaves a gap of at most
    midnight_fix_hours, is read as a call that crossed midnight. Later steps compare with the
    corrected time, so every step past midnight is corrected in one pass.
    """
    limit = timedelta(hours=policy.midnight_fix_hours)
    prev = None
    fixed: str | None = None
    for name in TIME_FIELDS:
        t = row.times.get(name)
        if t is None:
            continue
        if prev is not None and t < prev and timedelta(0) <= t + timedelta(days=1) - prev <= limit:
            t = t + timedelta(days=1)
            row.times[name] = t
            fixed = fixed or name
        prev = t
    return fixed


def _check_row(row: Row, policy: Policy, units: dict[str, list[UnitPeriod]] | None,
               zones: dict[str, Zone] | None, issues: list[Issue]) -> None:
    def flag(rule: str, fld: str, text: str) -> None:
        issues.append(Issue(rule, row.line, row.incident, fld, text))

    for name in ALWAYS_REQUIRED + (() if row.cancelled else ("en_route",)):
        if row.blank(name):
            flag("ER009", name, f"{name} time is missing")
    if row.blank("transport") != row.blank("at_hospital"):
        gap = "at_hospital" if row.blank("at_hospital") else "transport"
        flag("ER009", gap, f"{gap} time is missing while the other transport time is set")
    if not row.cancelled and row.blank("on_scene"):
        flag("ER003", "on_scene", "unit was not cancelled but has no on-scene time")
    moved = _fix_midnight(row, policy)
    if moved:
        row.midnight_fixed = True
        flag("ER005", moved, f"{moved} and later steps carried the previous date; moved one "
             "day forward")
    seq = [(n, row.time(n)) for n in CALL_STEPS if row.time(n)]
    for (a, ta), (b, tb) in zip(seq, seq[1:], strict=False):
        if ta and tb and tb < ta:
            flag("ER002", b, f"{b} is before {a}")
            break
    seq = [(n, row.time(n)) for n in UNIT_STEPS if row.time(n)]
    for (a, ta), (b, tb) in zip(seq, seq[1:], strict=False):
        if ta and tb and tb < ta:
            flag("ER004", b, f"{b} is before {a}")
            break
    er, os_ = row.time("en_route"), row.time("on_scene")
    if er and os_ and os_ >= er:
        travel = (os_ - er).total_seconds() / 60
        if travel < policy.min_travel_minutes or travel > policy.max_travel_minutes:
            flag("ER006", "on_scene", f"travel of {travel:.1f} minutes is outside "
                 f"{policy.min_travel_minutes:g} to {policy.max_travel_minutes:g}")
    rec = row.time("received")
    if units is not None:
        if row.unit not in units:
            flag("ER007", "unit", f"unit {row.unit or '(blank)'} is not in the units file")
        elif rec and period_on(units, row.unit, rec.date()) is None:
            flag("ER007", "unit", f"unit {row.unit} is not in service on {rec.date()}")
    # Mutual aid given is a call outside the county, so its zone is not in the county's file.
    if zones is not None and row.zone not in zones and row.mutual_aid != "given":
        flag("ER008", "zone", f"zone {row.zone or '(blank)'} is not in the zones file")
    if row.cancelled and not row.cancel_reason:
        flag("ER011", "cancel_reason", "cancelled response has no reason")


def parse_rows(raw_rows: list[dict[str, str]], policy: Policy,
               units: dict[str, list[UnitPeriod]] | None = None,
               zones: dict[str, Zone] | None = None) -> Dataset:
    """Check every row. With units or zones left out, the matching check is skipped."""
    rows: list[Row] = []
    issues: list[Issue] = []
    first: dict[str, tuple[str, str, str]] = {}
    seen: set[tuple[str, str]] = set()
    for n, raw in enumerate(raw_rows, start=2):
        clean = {k: (v or "").strip() for k, v in raw.items() if k is not None}
        row = _parse_row(clean, n, policy, issues)
        rows.append(row)
        if row.incident:
            ident = (clean.get("received", ""), clean.get("priority", ""), row.zone)
            if (row.incident, row.unit) in seen:
                issues.append(Issue("ER001", n, row.incident, "incident",
                                    f"unit {row.unit} is listed twice for incident "
                                    f"{row.incident}"))
            elif row.incident in first and first[row.incident] != ident:
                issues.append(Issue("ER001", n, row.incident, "incident",
                                    f"incident id {row.incident} is reused for a different call"))
            seen.add((row.incident, row.unit))
            first.setdefault(row.incident, ident)
        _check_row(row, policy, units, zones, issues)
    issues.sort(key=lambda i: (i.line, i.rule, i.field))
    return Dataset(rows, issues, units or {}, zones or {})


def load_text(text: str, policy: Policy, units_text: str | None = None,
              zones_text: str | None = None) -> Dataset:
    units = parse_units(units_text) if units_text is not None else None
    zones = parse_zones(zones_text, policy) if zones_text is not None else None
    return parse_rows(_table(text, REQUIRED_COLUMNS, "incidents"), policy, units, zones)


def load(path: str | Path, policy: Policy, units: str | Path | None = None,
         zones: str | Path | None = None) -> Dataset:
    """Read the incidents file; units.csv and zones.csv default to files next to it."""
    folder = Path(path).parent
    u = Path(units) if units else folder / "units.csv"
    z = Path(zones) if zones else folder / "zones.csv"
    return load_text(_read(path), policy, _read(u), _read(z))
