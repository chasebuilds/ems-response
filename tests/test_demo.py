"""The generator is seeded, plants each rule an exact number of times and nothing else."""

import csv
import io
import re
from collections import Counter, defaultdict
from datetime import datetime

import pytest

from ems_response import demo
from ems_response.analysis import analyze
from ems_response.loader import load_text
from ems_response.policy import default_policy
from ems_response.rules import RULES

POLICY = default_policy()
TEXT = demo.incidents_csv()
DS = load_text(TEXT, POLICY, demo.units_csv(), demo.zones_csv())
AN = analyze(DS, POLICY)
FOUND = Counter(i.rule for i in DS.issues)
ROWS = list(csv.DictReader(io.StringIO(TEXT)))


def test_planted_covers_every_rule():
    assert set(demo.PLANTED) == set(RULES)


@pytest.mark.parametrize("rule", list(RULES))
def test_rule_fires_exactly_its_planted_count(rule):
    assert FOUND[rule] == demo.PLANTED[rule]


def test_nothing_else_fires():
    assert sum(FOUND.values()) == sum(demo.PLANTED.values()) == 31


@pytest.mark.parametrize("rule", list(RULES))
def test_each_planted_fault_is_on_its_own_row(rule):
    lines = {i.line for i in DS.issues if i.rule == rule}
    others = {i.line for i in DS.issues if i.rule != rule}
    assert not lines & others


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_other_seeds_still_plant_exactly(seed):
    d = load_text(demo.incidents_csv(seed), POLICY, demo.units_csv(), demo.zones_csv())
    assert dict(Counter(i.rule for i in d.issues)) == demo.PLANTED


def test_same_seed_same_bytes():
    assert demo.incidents_csv(demo.SEED) == TEXT


def test_other_seed_differs():
    assert demo.incidents_csv(7) != TEXT


def test_header_is_the_documented_columns():
    assert TEXT.splitlines()[0] == (
        "incident,unit,priority,zone,density,received,answered,dispatched,en_route,on_scene,"
        "patient_contact,transport,at_hospital,clear,mutual_aid,cancelled,cancel_reason")


def test_incident_ids_are_synthetic_shaped():
    assert all(re.fullmatch(r"CAD-\d{6}-\d{4}", r["incident"]) for r in ROWS)


def test_rows_sorted_by_received():
    stamps = [r["received"] for r in ROWS]
    assert stamps == sorted(stamps)


def test_span_and_size():
    assert AN.totals["first_day"] == "2026-01-05" and AN.totals["last_day"] == "2026-03-29"
    assert 4000 < len(ROWS) < 6000


def test_timestamps_have_seconds():
    assert all(len(r["received"]) == 19 for r in ROWS)


def test_multi_unit_incidents_exist_and_share_call_fields():
    groups = defaultdict(list)
    for r in ROWS:
        groups[r["incident"]].append(r)
    multi = [g for g in groups.values() if len(g) > 1]
    assert len(multi) > 300
    clean = [g for g in multi if len({(r["received"], r["priority"], r["zone"]) for r in g}) == 1]
    assert len(multi) - len(clean) == 1  # the one planted reused incident id


def test_redispatches_exist():
    assert AN.cancellations["redispatched_incidents"] > 50
    assert any(r["reason"] == "diverted to a higher priority call"
               for r in AN.cancellations["reasons"])


def test_cancelled_incidents_exist():
    assert AN.totals["no_arrival_incidents"] > 50 and AN.cancellations["responses"] > 150


def test_mutual_aid_both_ways():
    assert sum(m["received"] for m in AN.mutual_aid) > 20
    assert sum(m["given"] for m in AN.mutual_aid) > 20


def test_midnight_crossings_happen_naturally_too():
    crossing = [r for r in ROWS if r["clear"] and r["clear"][:10] > r["received"][:10]]
    assert len(crossing) > 50


def test_priority_mix():
    c = Counter(r["priority"] for r in ROWS)
    assert {"1", "2", "3", "4"} <= set(c) and c["2"] > c["4"]


def test_story_is_found_by_the_code():
    s = AN.story
    assert s["zone"] == demo.STORY_ZONE and s["priority"] == 1
    assert s["move"]["unit"] == demo.MOVED_UNIT
    assert s["move"]["date"] == demo.MOVE_DATE.isoformat()


def test_story_date_is_the_first_call_after_the_move():
    first_after = min(r.day for r in AN.resps if r.zone == "R2" and r.priority == 1
                      and r.day >= demo.MOVE_DATE)
    assert AN.story["date"] == first_after.isoformat()


def test_story_numbers():
    s = AN.story
    assert (s["p_before"], s["p_after"], s["n_before"], s["n_after"]) == (17.4, 25.7, 60, 57)
    assert (s["within_before"], s["within_after"]) == (70.0, 22.8)


def test_story_is_not_hard_coded():
    src = (demo.__file__.replace("demo.py", "analysis.py"))
    text = open(src, encoding="utf-8").read()
    assert "R2" not in text and "M7" not in text and "2026" not in text


def test_moved_unit_has_two_periods():
    assert [st for u, _, st, *_ in demo.UNITS if u == "M7"] == ["Station 6", "Station 3"]


def test_planted_faults_avoid_story_zone():
    bad = {i.line for i in DS.issues}
    assert not any(r.zone == "R2" for r in DS.rows if r.line in bad)


def test_names_are_fictional():
    assert all(not re.search(r"\b(County|City|Street|Avenue)\b", n) for _, n, _ in demo.ZONES)
    assert "fictional" in demo.OUTSIDE


def test_zones_csv_matches_incident_densities():
    dens = {z: d for z, _, d in demo.ZONES}
    for r in ROWS:
        if r["zone"] in dens:
            assert r["density"] == dens[r["zone"]]


def test_logn_seconds_bounds():
    import random

    rng = random.Random(1)
    for _ in range(200):
        s = demo._secs(rng, 1, 2, 0.5, 3).total_seconds()
        assert 30 <= s <= 180


def test_write_demo_files(tmp_path):
    files = demo.write_demo(tmp_path / "d")
    names = sorted(p.relative_to(tmp_path / "d").as_posix() for p in files)
    assert names == ["incidents.csv", "out/issues.csv", "out/report.html", "out/report.json",
                     "out/report.txt", "policy.toml", "units.csv", "zones.csv"]


def test_write_demo_inputs_only(tmp_path):
    files = demo.write_demo(tmp_path / "d", inputs_only=True)
    assert len(files) == 4 and not (tmp_path / "d" / "out" / "report.html").exists()


def test_write_demo_uses_lf(tmp_path):
    for p in demo.write_demo(tmp_path / "d", inputs_only=True):
        assert b"\r" not in p.read_bytes()


def test_given_calls_are_flagged_given():
    given = [r for r in ROWS if r["mutual_aid"] == "given"]
    # A call outside the county carries the neighbour's area code, never a county zone.
    county = {z for z, _, _ in demo.ZONES}
    assert given and all(r["zone"] == demo.GIVEN_ZONE not in county for r in given)


def test_received_calls_use_outside_units():
    rec = [r for r in ROWS if r["mutual_aid"] == "received"]
    assert rec and {r["unit"] for r in rec} <= {"MA1", "MA2"}


def test_every_day_has_calls():
    days = {r["received"][:10] for r in ROWS}
    assert len(days) == demo.DAYS
    assert min(days) == demo.START.isoformat()
    assert datetime.fromisoformat(max(days)).date().isoformat() == "2026-03-29"
