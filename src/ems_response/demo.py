"""Seeded generator for the synthetic demo: CAD response rows, a unit move and planted faults.

Everything comes from one random.Random(seed) and fixed dates, so the output is the same on
every machine. The county, zones, stations and units are invented ("Synthetic County
(fictional)"); no real agency, place, person or call is described.

The demo simulates unit availability: each call takes the first free unit from its own zone,
then from a neighbouring zone, then from an outside agency (mutual aid received). Unit M7 is
moved out of rural zone R2 on MOVE_DATE, which is what the story finder should discover from
the data and the units file alone.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path

from ems_response.model import COLUMNS, TIME_FIELDS
from ems_response.policy import POLICY_TOML
from ems_response.timeparse import fmt

SEED = 20260105
START = date(2026, 1, 5)
DAYS = 84
MOVE_DATE = date(2026, 2, 16)
MOVED_UNIT = "M7"
STORY_ZONE = "R2"

# Planted data faults: rule id to how many times the demo plants it.
PLANTED = {"ER001": 3, "ER002": 3, "ER003": 3, "ER004": 3, "ER005": 4, "ER006": 3, "ER007": 2,
           "ER008": 2, "ER009": 3, "ER010": 3, "ER011": 2}

ZONES = (("U1", "Urban core", "urban"), ("U2", "Urban east", "urban"),
         ("S1", "Suburban north", "suburban"), ("S2", "Suburban south", "suburban"),
         ("R1", "Rural east", "rural"), ("R2", "Rural central", "rural"),
         ("R3", "Rural south", "rural"))
DENSITY = {z: d for z, _, d in ZONES}
NEIGHBOURS = {"U1": ("U2", "S1"), "U2": ("U1", "S2"), "S1": ("U1", "S2", "R1"),
              "S2": ("U2", "S1", "R2"), "R1": ("S1", "R2"), "R2": ("S2", "R1", "R3"),
              "R3": ("R2", "S2")}
STATION_ZONE = {"Station 1": "U1", "Station 2": "U2", "Station 3": "S1", "Station 4": "S2",
                "Station 5": "R1", "Station 6": "R2", "Station 7": "R3"}
OUTSIDE = "Neighbouring agency (fictional)"
# (unit, type, station, on duty, first day, last day); M7 has two periods because it moves.
UNITS = (
    ("M1", "ALS", "Station 1", "00:00-24:00", None, None),
    ("M2", "ALS", "Station 1", "08:00-20:00", None, None),
    ("M3", "ALS", "Station 2", "00:00-24:00", None, None),
    ("M4", "BLS", "Station 2", "00:00-24:00", None, None),
    ("M5", "ALS", "Station 3", "00:00-24:00", None, None),
    ("M6", "BLS", "Station 4", "00:00-24:00", None, None),
    ("M7", "ALS", "Station 6", "00:00-24:00", None, MOVE_DATE - timedelta(days=1)),
    ("M7", "ALS", "Station 3", "00:00-24:00", MOVE_DATE, None),
    ("M8", "ALS", "Station 5", "00:00-24:00", None, None),
    ("M9", "BLS", "Station 7", "00:00-24:00", None, None),
    ("M10", "BLS", "Station 4", "10:00-22:00", None, None),
    ("MA1", "ALS", OUTSIDE, "", None, None),
    ("MA2", "BLS", OUTSIDE, "", None, None),
)
# Calls per day by zone, priority mix and relative volume by hour of day.
VOLUME = {"U1": 13, "U2": 10, "S1": 7, "S2": 6, "R1": 4, "R2": 6, "R3": 4}
PRIORITY_MIX = {1: 0.22, 2: 0.30, 3: 0.30, 4: 0.18}
HOURS = [2, 2, 1.5, 1.5, 1.5, 2, 3, 4, 5, 6, 6, 6, 6, 6, 6, 6, 6, 6, 5.5, 5, 4.5, 4, 3, 2.5]
# Median minutes (lognormal noise around each).
PROCESSING = {1: 0.85, 2: 1.05, 3: 1.6, 4: 2.3}
TRAVEL_HOME = {"urban": 4.5, "suburban": 6.5, "rural": 9.0}
TRAVEL_NEXT = {"urban": 3.5, "suburban": 5.0, "rural": 7.5}
TRAVEL_OUTSIDE = 10.0
TO_HOSPITAL = {"urban": 9.0, "suburban": 14.0, "rural": 24.0}
TRANSPORT_RATE = {1: 0.85, 2: 0.75, 3: 0.6, 4: 0.45}
SECOND_UNIT = {1: 0.35, 2: 0.1, 3: 0.0, 4: 0.0}
REDISPATCH = 0.03
CALLER_CANCEL = {1: 0.0, 2: 0.01, 3: 0.05, 4: 0.06}
CANCEL_REASONS = ("cancelled by caller", "patient left the scene", "handled by law enforcement")
GIVEN_PER_DAY = 0.5
GIVEN_ZONE = "NBR"  # the neighbouring agency's area, outside zones.csv


@dataclass
class Rec:
    """One unit row being built."""

    idx: int
    incident: str
    unit: str
    priority: int
    zone: str
    times: dict[str, datetime | None]
    mutual_aid: str = ""
    cancelled: bool = False
    reason: str = ""
    raw: dict[str, str] = field(default_factory=dict)  # overrides applied last
    single: bool = True


def _logn(rng: random.Random, med: float, sigma: float) -> float:
    return med * math.exp(sigma * rng.gauss(0, 1))


def _secs(rng: random.Random, med_min: float, sigma: float, lo: float, hi: float) -> timedelta:
    """A lognormal duration in whole seconds, kept between lo and hi minutes."""
    m = min(hi, max(lo, _logn(rng, med_min, sigma)))
    return timedelta(seconds=round(m * 60))


def _periods() -> dict[str, list[tuple[str, str, str, date | None, date | None]]]:
    out: dict[str, list[tuple[str, str, str, date | None, date | None]]] = {}
    for u, t, st, duty, a, b in UNITS:
        out.setdefault(u, []).append((t, st, duty, a, b))
    return out


PERIODS = _periods()


def unit_zone(unit: str, day: date) -> str | None:
    for _, st, _, a, b in PERIODS[unit]:
        if (a is None or day >= a) and (b is None or day <= b):
            return STATION_ZONE.get(st)
    return None


def _on_duty(unit: str, when: datetime) -> bool:
    for _, _, duty, a, b in PERIODS[unit]:
        d = when.date()
        if (a is None or d >= a) and (b is None or d <= b):
            if not duty:
                return False
            s, e = (int(x[:2]) for x in duty.split("-"))
            return s <= when.hour < e
    return False


class Fleet:
    """Which unit is free when, and which one a call in a zone gets."""

    def __init__(self) -> None:
        self.free: dict[str, datetime] = {u: datetime.min for u in PERIODS}
        self.outside = [u for u in PERIODS if PERIODS[u][0][1] == OUTSIDE]
        self.next_outside = 0

    def pick(self, zone: str, when: datetime, skip: set[str]) -> str | None:
        day = when.date()
        for z in (zone, *NEIGHBOURS[zone]):
            for u in PERIODS:
                if u in skip or u in self.outside or unit_zone(u, day) != z:
                    continue
                if _on_duty(u, when) and self.free[u] <= when:
                    return u
        return None

    def mutual_aid(self) -> str:
        u = self.outside[self.next_outside % len(self.outside)]
        self.next_outside += 1
        return u


def _travel(unit: str, zone: str, when: datetime, emergency: bool) -> float:
    dens = DENSITY[zone]
    home = unit_zone(unit, when.date())
    med = TRAVEL_HOME[dens]
    if home is None:
        med += TRAVEL_OUTSIDE
    elif home != zone:
        med += TRAVEL_NEXT[dens]
    if not emergency:
        med *= 1.2
    return med


def _respond(rng: random.Random, fleet: Fleet, rec: Rec, dispatched: datetime,
             emergency: bool, carry: bool) -> None:
    """Fill the unit steps after dispatch for a unit that reaches the scene."""
    t = rec.times
    t["dispatched"] = dispatched
    night = dispatched.hour < 6
    t["en_route"] = dispatched + _secs(rng, 1.45 if night else 0.95, 0.4, 0.2, 5)
    med = _travel(rec.unit, rec.zone, dispatched, emergency)
    t["on_scene"] = t["en_route"] + _secs(rng, med, 0.35, 1.5, 50)
    if carry:
        t["patient_contact"] = t["on_scene"] + _secs(
            rng, 1.2 if DENSITY[rec.zone] == "urban" else 1.5, 0.5, 0.25, 8)
        if rng.random() < TRANSPORT_RATE[rec.priority]:
            t["transport"] = t["patient_contact"] + _secs(
                rng, 12 if rec.priority == 1 else 15, 0.35, 4, 45)
            t["at_hospital"] = t["transport"] + _secs(rng, TO_HOSPITAL[DENSITY[rec.zone]], 0.3,
                                                      3, 55)
            busy = 1.3 if 12 <= t["at_hospital"].hour < 20 else 1.0
            t["clear"] = t["at_hospital"] + _secs(rng, 22 * busy, 0.5, 4, 120)
        else:
            t["clear"] = t["patient_contact"] + _secs(rng, 17, 0.4, 4, 60)
    fleet.free[rec.unit] = t["clear"] or t["on_scene"]


def _cancel_en_route(rng: random.Random, fleet: Fleet, rec: Rec, dispatched: datetime,
                     reason: str) -> datetime:
    t = rec.times
    t["dispatched"] = dispatched
    t["en_route"] = dispatched + _secs(rng, 0.9, 0.4, 0.2, 5)
    t["clear"] = t["en_route"] + _secs(rng, 2.5, 0.5, 0.5, 10)
    rec.cancelled, rec.reason = True, reason
    fleet.free[rec.unit] = t["clear"]
    return t["clear"]


def _blank_times() -> dict[str, datetime | None]:
    return dict.fromkeys(TIME_FIELDS)


def _calls(rng: random.Random) -> list[tuple[datetime, str, int, bool]]:
    """(received, zone, priority, given) for every call, in time order."""
    calls = []
    for d in range(DAYS):
        day = datetime.combine(START + timedelta(days=d), datetime.min.time())
        for zone, vol in VOLUME.items():
            k = vol * (0.8 + 0.4 * rng.random())
            n = int(k) + (1 if rng.random() < k - int(k) else 0)
            for _ in range(n):
                hour = rng.choices(range(24), weights=HOURS)[0]
                when = day + timedelta(hours=hour, seconds=rng.randrange(3600))
                pr = rng.choices(list(PRIORITY_MIX), weights=list(PRIORITY_MIX.values()))[0]
                calls.append((when, zone, pr, False))
        if rng.random() < GIVEN_PER_DAY:
            zone = rng.choice(["S2", "R1", "R3"])
            when = day + timedelta(hours=rng.randrange(8, 22), seconds=rng.randrange(3600))
            calls.append((when, zone, rng.choice([1, 2, 3]), True))
    calls.sort(key=lambda c: c[0])
    return calls


def _new(recs: list[Rec], inc: str, pr: int, zone: str, received: datetime,
         answered: datetime, unit: str, ma: str = "") -> Rec:
    r = Rec(len(recs), inc, unit, pr, zone, _blank_times(), mutual_aid=ma)
    r.times["received"], r.times["answered"] = received, answered
    recs.append(r)
    return r


def simulate(seed: int = SEED) -> list[Rec]:
    rng = random.Random(seed)
    fleet = Fleet()
    recs: list[Rec] = []
    per_day: dict[date, int] = {}
    for received, zone, pr, given in _calls(rng):
        per_day[received.date()] = per_day.get(received.date(), 0) + 1
        inc = f"CAD-{received:%y%m%d}-{per_day[received.date()]:04d}"
        emergency = pr <= 2
        answered = received + _secs(rng, 0.13, 0.5, 0.04, 1.5)
        dispatched = answered + _secs(rng, PROCESSING[pr], 0.45, 0.2, 8)

        new = partial(_new, recs, inc, pr, zone, received, answered)
        if given:
            unit = fleet.pick(zone, dispatched, set())
            if unit is None:
                continue
            _respond(rng, fleet, new(unit, "given"), dispatched, emergency, True)
            continue
        unit = fleet.pick(zone, dispatched, set())
        group: list[Rec] = []
        if unit is not None and rng.random() < REDISPATCH:
            first = new(unit)
            dispatched = _cancel_en_route(rng, fleet, first,
                                          dispatched, "diverted to a higher priority call")
            dispatched += timedelta(seconds=rng.randrange(10, 40))
            group.append(first)
            unit = fleet.pick(zone, dispatched, {unit})
        if unit is None:
            lead = new(fleet.mutual_aid(), "received")
        else:
            lead = new(unit)
        group.append(lead)
        if rng.random() < CALLER_CANCEL[pr]:
            _cancel_en_route(rng, fleet, lead, dispatched, rng.choice(CANCEL_REASONS))
        else:
            _respond(rng, fleet, lead, dispatched, emergency, True)
            if rng.random() < SECOND_UNIT[pr]:
                d2 = dispatched + timedelta(seconds=rng.randrange(20, 75))
                u2 = fleet.pick(zone, d2, {r.unit for r in group})
                if u2 is not None:
                    second = new(u2)
                    group.append(second)
                    _respond(rng, fleet, second, d2, emergency, False)
                    _join(rng, fleet, second, group)
        if len(group) > 1:
            for r in group:
                r.single = False
    return recs


def _join(rng: random.Random, fleet: Fleet, rec: Rec, group: list[Rec]) -> None:
    """A second unit clears a few minutes after the patient leaves with the first."""
    lead = next(r for r in group if r is not rec and not r.cancelled)
    lt = lead.times
    gone = lt["transport"] or lt["clear"]
    assert gone and rec.times["on_scene"]
    rec.times["clear"] = max(gone, rec.times["on_scene"]) + _secs(rng, 4, 0.5, 1, 20)
    fleet.free[rec.unit] = rec.times["clear"]


def _at(r: Rec, name: str) -> datetime:
    v = r.times[name]
    assert v is not None
    return v


def build(seed: int = SEED) -> tuple[list[Rec], dict[str, int]]:
    """Simulate, then plant each fault on its own single-unit row outside the story zone."""
    rng = random.Random(seed + 1)
    recs = simulate(seed)
    used: set[int] = set()

    def pick(pool: list[Rec], n: int) -> list[Rec]:
        got = rng.sample([r for r in pool if r.idx not in used], n)
        used.update(r.idx for r in got)
        return got

    free = [r for r in recs if r.single and not r.cancelled and not r.mutual_aid
            and r.zone != STORY_ZONE]
    carried = [r for r in free if r.times["transport"]]
    late = [r for r in free if _at(r, "received").hour == 23
            and _at(r, "clear").date() > _at(r, "received").date()]
    for r in pick(late, PLANTED["ER005"]):
        day = _at(r, "received").date()
        for k, v in r.times.items():
            if v and v.date() > day:
                r.times[k] = v - timedelta(days=1)
    a, b, c = pick(free, PLANTED["ER002"])
    for r in (a, b):
        r.times["answered"] = _at(r, "received") - timedelta(seconds=rng.randrange(10, 40))
    c.times["dispatched"] = _at(c, "answered") - timedelta(seconds=rng.randrange(20, 60))
    for r in pick(free, PLANTED["ER003"]):
        r.times["on_scene"] = None
    (a,) = pick(free, 1)
    a.times["en_route"] = _at(a, "dispatched") - timedelta(seconds=30)
    b, c = pick(carried, 2)
    b.times["at_hospital"] = _at(b, "transport") - timedelta(minutes=2)
    c.times["clear"] = _at(c, "at_hospital") - timedelta(minutes=3)
    for r in pick(free, 2):
        shift = _at(r, "en_route") + timedelta(minutes=rng.randrange(65, 95)) - _at(r, "on_scene")
        for k in ("on_scene", "patient_contact", "transport", "at_hospital", "clear"):
            v = r.times[k]
            if v:
                r.times[k] = v + shift
    (zero,) = pick(free, 1)
    zero.times["on_scene"] = zero.times["en_route"]
    for r, u in zip(pick(free, PLANTED["ER007"]), ("M12", "M30"), strict=True):
        r.unit = u
    for r, z in zip(pick(free, PLANTED["ER008"]), ("Z9", "OUT"), strict=True):
        r.zone = z
    for r, k in zip(pick(free, PLANTED["ER009"]), ("dispatched", "clear", "en_route"),
                    strict=True):
        r.times[k] = None
    a, b, c = pick([r for r in free if r.times["patient_contact"]], PLANTED["ER010"])
    a.raw["priority"] = "urgent"
    b.raw["patient_contact"] = "25:61"
    c.raw["mutual_aid"] = "maybe"
    cancels = [r for r in recs if r.single and r.cancelled and r.zone != STORY_ZONE]
    for r in pick(cancels, PLANTED["ER011"]):
        r.reason = ""
    x, y = sorted(pick(free, 2), key=lambda r: _at(r, "received"))
    y.incident = x.incident
    for r in pick(free, 2):
        recs.append(Rec(len(recs), r.incident, r.unit, r.priority, r.zone, dict(r.times),
                        r.mutual_aid, r.cancelled, r.reason, dict(r.raw)))
    return recs, dict(PLANTED)


def _cell(r: Rec, name: str) -> str:
    if name in r.raw:
        return r.raw[name]
    v = r.times.get(name)
    return fmt(v) if v else ""


def incidents_csv(seed: int = SEED) -> str:
    recs, _ = build(seed)
    recs.sort(key=lambda r: (r.times["received"] or datetime.min, r.incident,
                             r.times["dispatched"] or datetime.min, r.idx))
    lines = [",".join(COLUMNS)]
    for r in recs:
        # A mutual aid given call lies outside the county: it carries the neighbour's area code,
        # not a county zone (the simulation still uses the border zone it is next to).
        cells = {"incident": r.incident, "unit": r.unit, "priority": str(r.priority),
                 "zone": GIVEN_ZONE if r.mutual_aid == "given" else r.zone,
                 "density": DENSITY.get(r.zone, "rural"),
                 "mutual_aid": r.mutual_aid, "cancelled": "Y" if r.cancelled else "N",
                 "cancel_reason": r.reason}
        cells.update({k: v for k, v in r.raw.items() if k in cells})
        for name in TIME_FIELDS:
            cells[name] = _cell(r, name)
        lines.append(",".join(cells[c] for c in COLUMNS))
    return "\n".join(lines) + "\n"


def units_csv() -> str:
    lines = ["unit,type,station,zone,on_duty,start,end"]
    for u, t, st, duty, a, b in UNITS:
        lines.append(",".join([u, t, st, STATION_ZONE.get(st, ""), duty,
                               a.isoformat() if a else "", b.isoformat() if b else ""]))
    return "\n".join(lines) + "\n"


def zones_csv() -> str:
    return "zone,name,density\n" + "".join(f"{z},{n},{d}\n" for z, n, d in ZONES)


def write_demo(folder: str | Path, inputs_only: bool = False) -> list[Path]:
    """Write the three input CSVs and policy.toml, then every output unless inputs_only."""
    from ems_response.analysis import analyze
    from ems_response.html_report import to_html
    from ems_response.loader import load_text
    from ems_response.policy import load_policy_text
    from ems_response.reports import issues_csv, to_json, to_text

    out = Path(folder)
    (out / "out").mkdir(parents=True, exist_ok=True)
    text, units, zones = incidents_csv(), units_csv(), zones_csv()
    files = {out / "incidents.csv": text, out / "units.csv": units, out / "zones.csv": zones,
             out / "policy.toml": POLICY_TOML}
    if not inputs_only:
        policy = load_policy_text(POLICY_TOML)
        an = analyze(load_text(text, policy, units, zones), policy)
        files[out / "out" / "issues.csv"] = issues_csv(an)
        files[out / "out" / "report.txt"] = to_text(an)
        files[out / "out" / "report.json"] = to_json(an)
        files[out / "out" / "report.html"] = to_html(an)
    for p, t in files.items():
        p.write_text(t, encoding="utf-8", newline="\n")
    return list(files)
