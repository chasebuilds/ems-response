"""Small builders shared by the tests."""

from datetime import datetime, timedelta

from ems_response import demo
from ems_response.analysis import analyze
from ems_response.loader import parse_rows, parse_units, parse_zones
from ems_response.policy import default_policy
from ems_response.timeparse import fmt

POLICY = default_policy()
UNITS = parse_units(demo.units_csv())
ZONES = parse_zones(demo.zones_csv(), POLICY)
T0 = datetime(2026, 1, 6, 8, 0, 0)


def mk(inc="I1", unit="M1", priority="1", zone="U1", density="urban", received=T0, answer=10,
       proc=60, turnout=60, travel=300, contact=60, scene=None, ride=None, wall=None,
       clear=900, mutual_aid="", cancelled="N", reason="", **over):
    """A clean CSV row as a dict. Durations are seconds after the step before.

    With scene, ride and wall set the unit transports: on scene, transport (left scene),
    at hospital and clear follow each other. Without them the unit clears `clear` seconds after
    arriving. A cancelled row has no on-scene time and clears two minutes after going en route.
    """
    s = timedelta(seconds=1)
    t = {"received": received}
    t["answered"] = t["received"] + answer * s
    t["dispatched"] = t["answered"] + proc * s
    t["en_route"] = t["dispatched"] + turnout * s
    if cancelled == "Y":
        t["clear"] = t["en_route"] + 120 * s
    else:
        t["on_scene"] = t["en_route"] + travel * s
        t["patient_contact"] = t["on_scene"] + contact * s
        if scene is not None:
            t["transport"] = t["on_scene"] + scene * s
            t["at_hospital"] = t["transport"] + (ride or 600) * s
            t["clear"] = t["at_hospital"] + (wall or 1200) * s
        else:
            t["clear"] = t["on_scene"] + clear * s
    row = {"incident": inc, "unit": unit, "priority": str(priority), "zone": zone,
           "density": density, "mutual_aid": mutual_aid, "cancelled": cancelled,
           "cancel_reason": reason or ("cancelled by caller" if cancelled == "Y" else "")}
    for k in ("received", "answered", "dispatched", "en_route", "on_scene", "patient_contact",
              "transport", "at_hospital", "clear"):
        row[k] = fmt(t[k]) if k in t else ""
    row.update(over)
    return row


def ds(rows, policy=POLICY):
    return parse_rows(rows, policy, UNITS, ZONES)


def rules_of(rows, policy=POLICY):
    return [i.rule for i in ds(rows, policy).issues]


def run(rows, policy=POLICY):
    return analyze(ds(rows, policy), policy)


def many(n, start=T0, gap_minutes=60, **kw):
    """n clean rows with distinct incident ids, one every gap_minutes."""
    return [mk(inc=f"I{i}", received=start + timedelta(minutes=gap_minutes * i), **kw)
            for i in range(n)]
