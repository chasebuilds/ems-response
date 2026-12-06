"""Every data-quality rule: what fires it, what does not, and which rows leave the analysis."""

from datetime import datetime, timedelta

import pytest
from helpers import POLICY, T0, ds, mk, rules_of

from ems_response.loader import InputError, load_text, parse_rows, parse_units, parse_zones
from ems_response.model import TIME_FIELDS
from ems_response.rules import NON_BLOCKING, RULES
from ems_response.timeparse import fmt


def test_clean_row_has_no_findings():
    assert rules_of([mk()]) == []


def test_clean_transport_row_has_no_findings():
    assert rules_of([mk(scene=900, ride=600, wall=1500)]) == []


def test_clean_cancelled_row_has_no_findings():
    assert rules_of([mk(cancelled="Y")]) == []


def test_eleven_rules_with_ids_in_order():
    assert list(RULES) == [f"ER{n:03d}" for n in range(1, 12)]


def test_warnings_are_exactly_the_non_blocking_rules():
    assert NON_BLOCKING == {r for r, x in RULES.items() if x.severity == "warning"}
    assert NON_BLOCKING == {"ER005", "ER011"}


# ER001 duplicate incident id
def test_er001_same_unit_twice():
    assert rules_of([mk(), mk()]) == ["ER001"]


def test_er001_flags_the_later_row():
    d = ds([mk(), mk()])
    assert [i.line for i in d.issues] == [3]


def test_er001_two_units_on_one_incident_is_fine():
    assert rules_of([mk(unit="M1"), mk(unit="M3", turnout=90)]) == []


def test_er001_id_reused_for_another_call():
    later = T0 + timedelta(hours=3)
    assert rules_of([mk(), mk(unit="M3", received=later)]) == ["ER001"]


@pytest.mark.parametrize("over", [{"priority": "2"}, {"zone": "U2", "density": "urban"}])
def test_er001_id_reused_with_other_call_fields(over):
    assert rules_of([mk(), mk(unit="M3", **over)]) == ["ER001"]


def test_er001_once_per_row():
    later = T0 + timedelta(hours=3)
    assert rules_of([mk(), mk(received=later)]) == ["ER001"]


# ER002 call-taking out of order
def test_er002_answered_before_received():
    assert rules_of([mk(answer=-20)]) == ["ER002"]


def test_er002_dispatched_before_answered():
    assert rules_of([mk(proc=-30)]) == ["ER002"]


def test_er002_equal_times_are_fine():
    assert rules_of([mk(answer=0, proc=0)]) == []


# ER003 missing on scene
def test_er003_missing_on_scene():
    assert rules_of([mk(on_scene="")]) == ["ER003"]


def test_er003_not_for_cancelled():
    assert "ER003" not in rules_of([mk(cancelled="Y")])


# ER004 negative unit interval
@pytest.mark.parametrize("field,secs", [("en_route", -30), ("on_scene", -400),
                                        ("patient_contact", -400)])
def test_er004_unit_step_reversed(field, secs):
    r = mk(scene=900)
    base = {"en_route": r["dispatched"], "on_scene": r["en_route"],
            "patient_contact": r["on_scene"]}[field]
    r[field] = fmt(datetime.fromisoformat(base) + timedelta(seconds=secs))
    assert "ER004" in rules_of([r])


def test_er004_at_hospital_before_transport():
    r = mk(scene=900)
    r["at_hospital"] = fmt(datetime.fromisoformat(r["transport"]) - timedelta(minutes=2))
    assert rules_of([r]) == ["ER004"]


def test_er004_clear_before_at_hospital():
    r = mk(scene=900)
    r["clear"] = fmt(datetime.fromisoformat(r["at_hospital"]) - timedelta(minutes=3))
    assert rules_of([r]) == ["ER004"]


def test_er004_once_per_row():
    r = mk(scene=900)
    r["at_hospital"] = fmt(datetime.fromisoformat(r["transport"]) - timedelta(minutes=2))
    r["clear"] = fmt(datetime.fromisoformat(r["at_hospital"]) - timedelta(minutes=3))
    assert rules_of([r]).count("ER004") == 1


# ER005 midnight crossing
def _cross(**kw):
    r = mk(received=datetime(2026, 1, 6, 23, 52, 0), scene=900, **kw)
    for k in TIME_FIELDS:
        if r[k] and r[k][:10] == "2026-01-07":
            r[k] = "2026-01-06" + r[k][10:]
    return r


def test_er005_fires_and_is_a_warning():
    assert rules_of([_cross()]) == ["ER005"] and RULES["ER005"].severity == "warning"


def test_er005_corrects_the_times():
    d = ds([_cross()])
    row = d.rows[0]
    seq = [row.time(k) for k in TIME_FIELDS if row.time(k)]
    assert seq == sorted(seq) and row.midnight_fixed
    assert row.time("clear").date().isoformat() == "2026-01-07"


def test_er005_names_the_first_moved_step():
    d = ds([_cross()])
    assert d.issues[0].field in TIME_FIELDS and d.issues[0].field != "received"


def test_er005_row_stays_in_analysis():
    from ems_response.analysis import analyze

    an = analyze(ds([_cross()]), POLICY)
    assert an.totals["analyzed"] == 1


def test_correct_dates_across_midnight_are_fine():
    assert rules_of([mk(received=datetime(2026, 1, 6, 23, 52, 0), scene=900)]) == []


def test_small_reversal_is_not_read_as_midnight():
    assert rules_of([mk(answer=-30)]) == ["ER002"]


def test_midnight_fix_respects_policy_hours():
    from dataclasses import replace

    tight = replace(POLICY, midnight_fix_hours=0.01)
    assert "ER005" not in rules_of([_cross()], tight)


# ER006 implausible travel
@pytest.mark.parametrize("travel", [0, 10, 3601, 5400])
def test_er006_outside_range(travel):
    assert rules_of([mk(travel=travel)]) == ["ER006"]


@pytest.mark.parametrize("travel", [15, 60, 1800, 3600])
def test_er006_inside_range(travel):
    assert rules_of([mk(travel=travel)]) == []


# ER007 unknown unit
def test_er007_unit_not_listed():
    assert rules_of([mk(unit="M99")]) == ["ER007"]


def test_er007_blank_unit():
    assert rules_of([mk(unit="")]) == ["ER007"]


def test_er007_unit_out_of_service_on_that_date():
    units = parse_units("unit,type,station,zone,on_duty,start,end\n"
                        "M1,ALS,Station 1,U1,00:00-24:00,2026-02-01,\n")
    d = parse_rows([mk()], POLICY, units, None)
    assert [i.rule for i in d.issues] == ["ER007"]


def test_er007_moved_unit_is_in_service_both_sides():
    assert rules_of([mk(unit="M7", received=datetime(2026, 2, 10, 8, 0))]) == []
    assert rules_of([mk(unit="M7", received=datetime(2026, 2, 20, 8, 0))]) == []


def test_unit_case_is_ignored():
    assert rules_of([mk(unit="m1")]) == []


# ER008 unknown zone
@pytest.mark.parametrize("zone", ["Z9", "OUT", ""])
def test_er008_unknown_zone(zone):
    assert rules_of([mk(zone=zone)]) == ["ER008"]


def test_zone_case_is_ignored():
    assert rules_of([mk(zone="u1")]) == []


def test_checks_skip_without_units_and_zones():
    d = parse_rows([mk(unit="M99", zone="Z9")], POLICY)
    assert d.issues == []


# ER009 missing required timestamp
@pytest.mark.parametrize("field", ["received", "answered", "dispatched", "clear", "en_route"])
def test_er009_missing(field):
    r = mk()
    r[field] = ""
    assert "ER009" in rules_of([r])


def test_er009_cancelled_may_skip_en_route():
    assert rules_of([mk(cancelled="Y", en_route="")]) == []


@pytest.mark.parametrize("field", ["transport", "at_hospital"])
def test_er009_half_a_transport(field):
    r = mk(scene=900)
    r[field] = ""
    assert "ER009" in rules_of([r])


def test_patient_contact_is_optional():
    assert rules_of([mk(patient_contact="")]) == []


# ER010 unreadable value
@pytest.mark.parametrize("over", [{"priority": "urgent"}, {"priority": "9"}, {"priority": ""},
                                  {"density": "metro"}, {"mutual_aid": "maybe"},
                                  {"cancelled": "perhaps"}, {"incident": ""},
                                  {"patient_contact": "25:61"},
                                  {"transport": "2026-02-30T09:00"}])
def test_er010_unreadable(over):
    assert "ER010" in rules_of([mk(**over)])


@pytest.mark.parametrize("ma", ["", "given", "received", "GIVEN"])
def test_mutual_aid_values(ma):
    assert rules_of([mk(mutual_aid=ma)]) == []


# ER011 cancelled without reason
def test_er011_cancelled_without_reason():
    r = mk(cancelled="Y")
    r["cancel_reason"] = ""
    assert rules_of([r]) == ["ER011"]


def test_er011_not_for_uncancelled():
    assert rules_of([mk(cancel_reason="")]) == []


# Blocking
def test_blocked_lines_are_error_rows_only():
    r = mk(inc="I2", cancelled="Y")
    r["cancel_reason"] = ""
    d = ds([mk(inc="I1", unit="M99"), r])
    assert d.blocked == {2}


@pytest.mark.parametrize("rid", list(RULES))
def test_every_rule_has_a_title_and_severity(rid):
    assert RULES[rid].title and RULES[rid].severity in ("error", "warning")


def test_issues_sorted_by_line():
    d = ds([mk(inc="A", zone="Z9"), mk(inc="B", unit="M99")])
    assert [i.line for i in d.issues] == [2, 3]


# File-level reading
def test_missing_columns():
    with pytest.raises(InputError, match="missing column"):
        load_text("a,b\n1,2\n", POLICY)


def test_bom_is_ignored():
    from ems_response.model import COLUMNS

    r = mk()
    text = "﻿" + ",".join(COLUMNS) + "\n" + ",".join(r[c] for c in COLUMNS) + "\n"
    assert load_text(text, POLICY).issues == []


def test_header_case_and_spaces():
    from ems_response.model import COLUMNS

    r = mk()
    head = ",".join(f" {c.upper()} " for c in COLUMNS)
    text = head + "\n" + ",".join(r[c] for c in COLUMNS) + "\n"
    assert load_text(text, POLICY).rows[0].incident == "I1"


@pytest.mark.parametrize("text,msg", [
    ("zone,name\nU1,a\n", "missing column"),
    ("zone,name,density\n,a,urban\n", "blank"),
    ("zone,name,density\nU1,a,urban\nU1,b,rural\n", "twice"),
    ("zone,name,density\nU1,a,metro\n", "density"),
])
def test_bad_zones_file(text, msg):
    with pytest.raises(InputError, match=msg):
        parse_zones(text, POLICY)


HEAD = "unit,type,station,zone,on_duty,start,end\n"


@pytest.mark.parametrize("line,msg", [
    (",ALS,S,U1,00:00-24:00,,", "blank"),
    ("M1,XLS,S,U1,00:00-24:00,,", "ALS or BLS"),
    ("M1,ALS,S,U1,7-19,,", "clock"),
    ("M1,ALS,S,U1,07:00,,", "on_duty"),
    ("M1,ALS,S,U1,25:00-26:00,,", "clock"),
    ("M1,ALS,S,U1,00:00-24:00,2026-02-01,2026-01-01", "before start"),
    ("M1,ALS,S,U1,00:00-24:00,soon,", "date"),
])
def test_bad_units_file(line, msg):
    with pytest.raises(InputError, match=msg):
        parse_units(HEAD + line + "\n")


def test_overlapping_unit_periods_rejected():
    with pytest.raises(InputError, match="overlap"):
        parse_units(HEAD + "M1,ALS,S,U1,00:00-24:00,,2026-02-10\n"
                    "M1,ALS,T,U2,00:00-24:00,2026-02-01,\n")


def test_outside_unit_has_no_duty():
    u = parse_units(HEAD + "MA1,ALS,Outside,,,,\n")
    assert u["MA1"][0].outside and u["MA1"][0].duty_minutes(10) == 0


@pytest.mark.parametrize("duty,hour,want", [("00:00-24:00", 5, 60), ("08:00-20:00", 7, 0),
                                            ("08:00-20:00", 8, 60), ("08:00-20:00", 20, 0),
                                            ("22:00-06:00", 23, 60), ("22:00-06:00", 3, 60),
                                            ("22:00-06:00", 12, 0), ("08:30-20:00", 8, 30)])
def test_duty_minutes(duty, hour, want):
    u = parse_units(HEAD + f"M1,ALS,S,U1,{duty},,\n")
    assert u["M1"][0].duty_minutes(hour) == want
