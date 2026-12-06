"""Response-time analysis over the rows that passed the data-quality rules.

One incident can have several unit rows. Incident intervals (all minutes) are:
  call_answer     = answered - received
  call_processing = first dispatch of any unit - answered
  turnout         = en_route - dispatched          (first unit on scene)
  travel          = on_scene - en_route            (first unit on scene)
  total_response  = first on_scene - received
  on_scene        = transport - on_scene for the transporting unit, else clear - on_scene
  transport       = at_hospital - transport        (transporting unit)
  hospital_wall   = clear - at_hospital            (transporting unit)
The first unit on scene defines the response, so an incident with three units counts once.
After a re-dispatch the parts need not add up to the total, because call processing ends at the
first dispatch and turnout starts at the arriving unit's own dispatch.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from ems_response.loader import Dataset, period_on
from ems_response.model import Row
from ems_response.policy import TARGETED, Policy
from ems_response.stats import median, pct, percentile, r1, summary

INTERVALS = ("call_answer", "call_processing", "turnout", "travel", "total_response",
             "on_scene", "transport", "hospital_wall")
DIMENSIONS = ("priority", "zone", "density", "hour", "month")
CLASSES = ("emergency", "non-emergency")
LABELS = {"call_answer": "Call answer", "call_processing": "Call processing",
          "turnout": "Turnout", "travel": "Travel", "total_response": "Total response",
          "on_scene": "On scene", "transport": "Transport", "hospital_wall": "Hospital wall"}


def _mins(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / 60


@dataclass(frozen=True)
class Resp:
    """One incident in the response-time statistics, measured from its first unit on scene."""

    incident: str
    priority: int
    cls: str
    zone: str
    density: str
    received: datetime
    first_unit: str
    units: int
    mutual_aid_received: bool
    redispatched: bool
    values: dict[str, float | None] = field(default_factory=dict)

    @property
    def day(self) -> date:
        return self.received.date()

    def label(self, dim: str) -> str:
        if dim == "hour":
            return f"{self.received.hour:02d}"
        if dim == "month":
            return self.received.strftime("%Y-%m")
        return str(getattr(self, dim))


def _incident(rows: list[Row], policy: Policy) -> Resp | None:
    """Build the incident record, or None when no unit arrived."""
    arrived = [r for r in rows if not r.cancelled and r.time("on_scene")]
    if not arrived:
        return None
    first = min(arrived, key=lambda r: (r.time("on_scene"), r.line))
    rec, ans = first.time("received"), first.time("answered")
    disp = min(t for r in rows if (t := r.time("dispatched")))
    fd, fe, fo = first.time("dispatched"), first.time("en_route"), first.time("on_scene")
    assert rec and ans and fd and fe and fo and first.priority is not None
    carriers = sorted((r for r in arrived if r.time("transport")),
                      key=lambda r: (r.time("transport"), r.line))
    v: dict[str, float | None] = {
        "call_answer": _mins(rec, ans), "call_processing": _mins(ans, disp),
        "turnout": _mins(fd, fe), "travel": _mins(fe, fo), "total_response": _mins(rec, fo),
        "on_scene": None, "transport": None, "hospital_wall": None}
    if carriers:
        c = carriers[0]
        cs, ct, ch, cc = (c.time(n) for n in ("on_scene", "transport", "at_hospital", "clear"))
        assert cs and ct and ch and cc
        v.update(on_scene=_mins(cs, ct), transport=_mins(ct, ch), hospital_wall=_mins(ch, cc))
    else:
        cc = first.time("clear")
        assert cc
        v["on_scene"] = _mins(fo, cc)
    redis = any(r.cancelled and (t := r.time("dispatched")) and t < fd for r in rows)
    return Resp(first.incident, first.priority,
                "emergency" if policy.emergency(first.priority) else "non-emergency",
                first.zone, first.density, rec, first.unit, len(rows),
                any(r.mutual_aid == "received" for r in rows), redis, v)


@dataclass
class Assembly:
    usable_rows: list[Row]
    resps: list[Resp]
    error_incidents: set[str]
    given_incidents: set[str]
    no_arrival: list[str]
    clean_rows_left_out: int


def assemble(ds: Dataset, policy: Policy) -> Assembly:
    blocked = ds.blocked
    usable = [r for r in ds.rows if r.line not in blocked]
    bad = {r.incident for r in ds.rows if r.line in blocked and r.incident}
    groups: dict[str, list[Row]] = defaultdict(list)
    for r in usable:
        groups[r.incident].append(r)
    given = {k for k, rs in groups.items() if any(r.mutual_aid == "given" for r in rs)}
    resps, none_arrived = [], []
    for k in sorted(groups, key=lambda k: (groups[k][0].time("received"), k)):
        if k in bad or k in given:
            continue
        resp = _incident(groups[k], policy)
        if resp is None:
            none_arrived.append(k)
        else:
            resps.append(resp)
    left = sum(len(groups[k]) for k in bad if k in groups)
    return Assembly(usable, resps, bad, given, none_arrived, left)


def _cell(resps: list[Resp], policy: Policy) -> dict:
    out: dict = {"n": len(resps)}
    for iv in INTERVALS:
        vals = [x for r in resps if (x := r.values[iv]) is not None]
        s = summary(vals, policy.percentile, policy.min_n)
        if iv in TARGETED:
            hits = [x <= t for r in resps if (x := r.values[iv]) is not None
                    and (t := policy.target(iv, r.priority, r.density)) is not None]
            s.update(target_n=len(hits), within=sum(hits), pct=pct(sum(hits), len(hits)))
        out[iv] = s
    return out


def _order(dim: str, policy: Policy, keys: set[str]) -> list[str]:
    if dim == "priority":
        base = [str(p) for p in policy.priorities]
    elif dim == "density":
        base = list(policy.densities)
    elif dim == "hour":
        base = [f"{h:02d}" for h in range(24)]
    else:
        base = []
    return [k for k in base if k in keys] + sorted(k for k in keys if k not in base)


def breakdown(resps: list[Resp], dim: str, policy: Policy) -> list[dict]:
    """One row per key and class; emergency and non-emergency are never pooled."""
    groups: dict[tuple[str, str], list[Resp]] = defaultdict(list)
    for r in resps:
        groups[(r.label(dim), r.cls)].append(r)
    out = []
    for k in _order(dim, policy, {k for k, _ in groups}):
        for c in CLASSES:
            if (k, c) in groups:
                out.append({"key": k, "class": c, **_cell(groups[(k, c)], policy)})
    return out


def headline(resps: list[Resp], policy: Policy) -> dict[str, dict]:
    return {c: _cell([r for r in resps if r.cls == c], policy) for c in CLASSES}


def _split_hours(a: datetime, b: datetime) -> list[tuple[date, int, float]]:
    """Cut a span into (day, clock hour, minutes) pieces."""
    out = []
    cur = a
    while cur < b:
        edge = cur.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        end = min(edge, b)
        out.append((cur.date(), cur.hour, _mins(cur, end)))
        cur = end
    return out


def utilization(ds: Dataset, usable: list[Row], policy: Policy, first: date | None,
                last: date | None) -> list[dict]:
    """Unit hour utilization: committed time (dispatch to clear) over on-duty time.

    Every usable response counts, cancelled ones included. Committed minutes that fall in an
    hour the unit is off duty are reported apart and stay out of the ratio.
    """
    if first is None or last is None:
        return []
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    out = []
    for unit, periods in sorted(ds.units.items(), key=lambda kv: _unit_key(kv[0])):
        if all(p.outside for p in periods):
            continue
        duty = [0.0] * 24
        for d in days:
            p = period_on(ds.units, unit, d)
            if p:
                for h in range(24):
                    duty[h] += p.duty_minutes(h)
        busy = [0.0] * 24
        off = 0.0
        mine = [r for r in usable if r.unit == unit]
        for r in mine:
            a, b = r.time("dispatched"), r.time("clear")
            if not a or not b:
                continue
            for d, h, m in _split_hours(a, b):
                p = period_on(ds.units, unit, d)
                if p and p.duty_minutes(h) > 0:
                    busy[h] += m
                else:
                    off += m
        total_duty = sum(duty)
        hours = []
        for h in range(24):
            u = round(busy[h] / duty[h], 3) if duty[h] else None
            hours.append({"hour": f"{h:02d}", "duty_hours": r1(duty[h] / 60),
                          "busy_hours": r1(busy[h] / 60), "uhu": u,
                          "flag": u is not None and u > policy.uhu_flag})
        uhu = round(sum(busy) / total_duty, 3) if total_duty else 0.0
        stations = []
        for p in periods:
            if p.station not in stations:
                stations.append(p.station)
        out.append({"unit": unit, "type": periods[-1].type, "stations": stations,
                    "responses": len(mine), "cancelled": sum(r.cancelled for r in mine),
                    "duty_hours": r1(total_duty / 60), "busy_hours": r1(sum(busy) / 60),
                    "off_duty_hours": r1(off / 60), "uhu": uhu,
                    "flag": uhu > policy.uhu_flag,
                    "flagged_hours": [x["hour"] for x in hours if x["flag"]], "hours": hours})
    return out


def _unit_key(u: str) -> tuple[str, int, str]:
    head = u.rstrip("0123456789")
    tail = u[len(head):]
    return (head, int(tail) if tail else -1, u)


def mutual_aid(ds: Dataset, asm: Assembly) -> list[dict]:
    """Received by the zone of the call; given by the home zone of the county unit that went,
    because a call outside the county has no county zone."""
    given: dict[str, set[str]] = defaultdict(set)
    for r in asm.usable_rows:
        if r.mutual_aid == "given" and r.incident not in asm.error_incidents:
            rec = r.time("received")
            p = period_on(ds.units, r.unit, rec.date()) if rec else None
            given[p.zone if p and p.zone else r.zone].add(r.incident)
    received: dict[str, int] = defaultdict(int)
    total: dict[str, int] = defaultdict(int)
    for x in asm.resps:
        total[x.zone] += 1
        received[x.zone] += x.mutual_aid_received
    out = []
    for z in sorted(set(ds.zones) | set(given) | set(total)):
        g, rc = len(given[z]), received[z]
        if not (g or rc or total[z]):
            continue
        out.append({"zone": z, "name": ds.zones[z].name if z in ds.zones else z,
                    "incidents": total[z], "received": rc,
                    "received_pct": pct(rc, total[z]), "given": g, "net": g - rc})
    return out


def cancellations(asm: Assembly) -> dict:
    canc = [r for r in asm.usable_rows if r.cancelled]
    reasons: dict[str, int] = defaultdict(int)
    for r in canc:
        reasons[r.cancel_reason or "(no reason)"] += 1
    mins = sum(_mins(a, b) for r in canc if (a := r.time("dispatched")) and (b := r.time("clear")))
    # Responses and incidents are different counts: an incident with no arrival can have two
    # cancelled responses, so the split below is in responses and adds up to the total only
    # when every cancel sits on one of these two kinds of incident.
    redis = {x.incident for x in asm.resps if x.redispatched}
    none = set(asm.no_arrival)
    return {"responses": len(canc),
            "on_redispatched": sum(r.incident in redis for r in canc),
            "on_no_arrival": sum(r.incident in none for r in canc),
            "before_arrival": sum(r.time("on_scene") is None for r in canc),
            "after_arrival": sum(r.time("on_scene") is not None for r in canc),
            "busy_hours": r1(mins / 60), "no_arrival_incidents": len(asm.no_arrival),
            "redispatched_incidents": sum(x.redispatched for x in asm.resps),
            "reasons": [{"reason": k, "n": reasons[k]}
                        for k in sorted(reasons, key=lambda k: (-reasons[k], k))]}


def _moves(ds: Dataset) -> list[dict]:
    out = []
    for unit, periods in ds.units.items():
        for a, b in zip(periods, periods[1:], strict=False):
            if a.station != b.station and b.start:
                out.append({"unit": unit, "date": b.start, "from_station": a.station,
                            "from_zone": a.zone, "to_station": b.station, "to_zone": b.zone})
    return sorted(out, key=lambda m: (m["date"], m["unit"]))


def find_story(resps: list[Resp], ds: Dataset, policy: Policy) -> dict | None:
    """The zone whose story-priority travel time rises most across one date.

    For each zone every day boundary with at least story_min_side incidents on each side is
    tried, and the split with the biggest rise in median travel wins (the median is steadier than
    the percentile on small groups; a tie goes to the bigger rise in the mean). Below
    story_min_rise minutes nothing is reported. A unit whose station changed within
    story_link_days of that date, into or out of the zone, is named as the likely cause; the
    move comes from the units file, not from the incidents.
    """
    sp, side = policy.story_priority, policy.story_min_side
    groups: dict[str, list[Resp]] = defaultdict(list)
    for r in resps:
        if r.priority == sp and r.values["travel"] is not None:
            groups[r.zone].append(r)
    best: tuple[float, float, str, int] | None = None
    for z in sorted(groups):
        rs = sorted(groups[z], key=lambda r: (r.received, r.incident))
        groups[z] = rs
        tv = [r.values["travel"] or 0 for r in rs]
        for i in range(side, len(rs) - side + 1):
            if rs[i].day == rs[i - 1].day:
                continue
            rise = median(tv[i:]) - median(tv[:i])
            mean_rise = sum(tv[i:]) / (len(tv) - i) - sum(tv[:i]) / i
            if best is None or (rise, mean_rise) > best[:2]:
                best = (rise, mean_rise, z, i)
    if best is None or best[0] < policy.story_min_rise:
        return None
    rise, _, z, i = best
    before, after = groups[z][:i], groups[z][i:]
    split = after[0].day
    p = policy.percentile

    def tv(xs: list[Resp]) -> list[float]:
        return [r.values["travel"] or 0 for r in xs]

    def within(xs: list[Resp]) -> float:
        hits = [(r.values["travel"] or 0) <= t for r in xs
                if (t := policy.target("travel", r.priority, r.density)) is not None]
        return pct(sum(hits), len(hits))

    others = [r for r in resps if r.priority == sp and r.zone != z
              and r.values["travel"] is not None]
    ob, oa = [r for r in others if r.day < split], [r for r in others if r.day >= split]
    # The pooled figure can hide a neighbour that also slowed (it may be covering the zone), so
    # the other zone with the biggest percentile rise is named too.
    spill = None
    for oz in sorted({r.zone for r in others}):
        b = tv([r for r in ob if r.zone == oz])
        a = tv([r for r in oa if r.zone == oz])
        if len(b) >= policy.min_n and len(a) >= policy.min_n:
            d = percentile(a, p) - percentile(b, p)
            if spill is None or d > spill[0]:
                spill = (d, oz, percentile(b, p), percentile(a, p))
    link =[m for m in _moves(ds) if abs((m["date"] - split).days) <= policy.story_link_days
            and z in (m["from_zone"], m["to_zone"])]
    name = ds.zones[z].name if z in ds.zones else z
    density = ds.zones[z].density if z in ds.zones else before[0].density
    s = {"zone": z, "zone_name": name, "density": density, "priority": sp,
         "date": split.isoformat(), "n_before": len(before), "n_after": len(after),
         "median_before": r1(median(tv(before))), "median_after": r1(median(tv(after))),
         "p_before": r1(percentile(tv(before), p)), "p_after": r1(percentile(tv(after), p)),
         "rise": r1(rise), "within_before": within(before), "within_after": within(after),
         "others_p_before": r1(percentile(tv(ob), p)) if len(ob) >= policy.min_n else None,
         "others_p_after": r1(percentile(tv(oa), p)) if len(oa) >= policy.min_n else None,
         "next_zone": None, "move": None}
    if spill:
        s["next_zone"] = {"zone": spill[1], "p_before": r1(spill[2]), "p_after": r1(spill[3]),
                          "rise": r1(spill[0])}
    pl = policy.plabel
    text = (f"Priority {sp} travel in zone {z} ({name}, {density}) rose from a {pl} of "
            f"{s['p_before']:g} minutes before {s['date']} to {s['p_after']:g} minutes from then "
            f"on ({s['n_before']} and {s['n_after']} incidents; median {s['median_before']:g} "
            f"to {s['median_after']:g}). Within the travel target: {s['within_before']}% then "
            f"{s['within_after']}%.")
    if s["others_p_before"] is not None and s["others_p_after"] is not None:
        text += (f" All other zones pooled went from {s['others_p_before']:g} to "
                 f"{s['others_p_after']:g}.")
    nz = s["next_zone"]
    if nz and nz["rise"] > 0:
        text += (f" Of the other zones, {nz['zone']} rose most, from {nz['p_before']:g} to "
                 f"{nz['p_after']:g}.")
    if link:
        m = link[0]
        s["move"] = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in m.items()}
        text += (f" The units file shows unit {m['unit']} moving from {m['from_station']} "
                 f"(zone {m['from_zone']}) to {m['to_station']} (zone {m['to_zone']}) on "
                 f"{m['date'].isoformat()}.")
    s["text"] = text
    return s


def trend(resps: list[Resp], policy: Policy, zone: str | None, first: date | None) -> dict:
    """Story-priority travel by bins of trend_bin_days: one zone against every other zone."""
    sp = policy.story_priority
    rs = [r for r in resps if r.priority == sp and r.values["travel"] is not None]
    if not rs or first is None:
        return {"zone": zone, "bin_days": policy.trend_bin_days, "bins": []}
    last = max(r.day for r in rs)
    nbins = (last - first).days // policy.trend_bin_days + 1
    bins = []
    for b in range(nbins):
        start = first + timedelta(days=b * policy.trend_bin_days)
        end = start + timedelta(days=policy.trend_bin_days)
        inb = [r for r in rs if start <= r.day < end]
        one = [r.values["travel"] or 0 for r in inb if r.zone == zone]
        rest = [r.values["travel"] or 0 for r in inb if r.zone != zone]
        bins.append({"start": start.isoformat(),
                     "zone": summary(one, policy.percentile, policy.min_n),
                     "others": summary(rest, policy.percentile, policy.min_n)})
    return {"zone": zone, "bin_days": policy.trend_bin_days, "bins": bins}


def zone_month(resps: list[Resp], policy: Policy) -> list[dict]:
    """Story-priority travel by zone and month, the table behind the story."""
    sp = policy.story_priority
    months = sorted({r.label("month") for r in resps})
    out = []
    for z in sorted({r.zone for r in resps}):
        cells = []
        for m in months:
            vals = [r.values["travel"] or 0 for r in resps if r.zone == z and r.priority == sp
                    and r.label("month") == m and r.values["travel"] is not None]
            cells.append({"month": m, **summary(vals, policy.percentile, policy.min_n)})
        out.append({"zone": z, "months": cells})
    return out


@dataclass
class Analysis:
    policy: Policy
    dataset: Dataset
    resps: list[Resp]
    totals: dict
    headline: dict[str, dict]
    breakdowns: dict[str, list[dict]]
    utilization: list[dict]
    mutual_aid: list[dict]
    cancellations: dict
    story: dict | None
    trend: dict
    zone_month: list[dict]


def analyze(ds: Dataset, policy: Policy) -> Analysis:
    asm = assemble(ds, policy)
    resps = asm.resps
    days = [t.date() for r in asm.usable_rows if (t := r.time("received"))]
    first, last = (min(days), max(days)) if days else (None, None)
    util = utilization(ds, asm.usable_rows, policy, first, last)
    story = find_story(resps, ds, policy)
    flagged = {i.line for i in ds.issues}
    blocked = ds.blocked
    incidents = {r.incident for r in ds.rows if r.incident}
    totals = {
        "rows": len(ds.rows), "usable_rows": len(asm.usable_rows),
        "error_rows": len(blocked), "warning_only_rows": len(flagged - blocked),
        "flagged_rows": len(flagged), "issues": len(ds.issues),
        "errors": sum(i.severity == "error" for i in ds.issues),
        "warnings": sum(i.severity == "warning" for i in ds.issues),
        "cancelled_rows": sum(r.cancelled for r in asm.usable_rows),
        "incidents": len(incidents), "analyzed": len(resps),
        "error_incidents": len(asm.error_incidents),
        "clean_rows_left_out": asm.clean_rows_left_out,
        "given_incidents": len(asm.given_incidents - asm.error_incidents),
        "no_arrival_incidents": len(asm.no_arrival),
        "multi_unit": sum(r.units > 1 for r in resps),
        "emergency": sum(r.cls == "emergency" for r in resps),
        "non_emergency": sum(r.cls == "non-emergency" for r in resps),
        "flagged_units": sum(u["flag"] for u in util),
        "first_day": first.isoformat() if first else "",
        "last_day": last.isoformat() if last else ""}
    return Analysis(
        policy, ds, resps, totals, headline(resps, policy),
        {d: breakdown(resps, d, policy) for d in DIMENSIONS}, util, mutual_aid(ds, asm),
        cancellations(asm), story, trend(resps, policy, story["zone"] if story else None, first),
        zone_month(resps, policy))
