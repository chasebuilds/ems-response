"""Incident assembly, intervals, breakdowns, targets, utilization, mutual aid and the story."""

from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from helpers import POLICY, T0, ds, many, mk, run

from ems_response.analysis import (
    CLASSES,
    DIMENSIONS,
    INTERVALS,
    _split_hours,
    analyze,
    breakdown,
    find_story,
)
from ems_response.loader import parse_rows, parse_units, parse_zones


def one(an):
    assert len(an.resps) == 1
    return an.resps[0]


def test_single_unit_intervals():
    r = one(run([mk(answer=10, proc=60, turnout=60, travel=300)]))
    v = r.values
    assert v["call_answer"] == pytest.approx(10 / 60)
    assert v["call_processing"] == 1.0 and v["turnout"] == 1.0 and v["travel"] == 5.0
    assert v["total_response"] == pytest.approx(7 + 10 / 60)


def test_non_transport_on_scene_runs_to_clear():
    v = one(run([mk(clear=1200)])).values
    assert v["on_scene"] == 20.0 and v["transport"] is None and v["hospital_wall"] is None


def test_transport_intervals():
    v = one(run([mk(scene=900, ride=600, wall=1500)])).values
    assert (v["on_scene"], v["transport"], v["hospital_wall"]) == (15.0, 10.0, 25.0)


def test_first_arriving_unit_defines_response():
    a = mk(unit="M1", turnout=60, travel=600)
    b = mk(unit="M3", proc=90, turnout=30, travel=120)
    r = one(run([a, b]))
    assert r.first_unit == "M3" and r.units == 2
    assert r.values["travel"] == 2.0 and r.values["turnout"] == 0.5


def test_multi_unit_incident_counts_once():
    an = run([mk(unit="M1"), mk(unit="M3", travel=400), mk(unit="M5", travel=500)])
    assert an.totals["analyzed"] == 1 and an.totals["multi_unit"] == 1
    assert an.headline["emergency"]["n"] == 1


def test_call_processing_ends_at_first_dispatch_of_any_unit():
    a = mk(unit="M1", proc=40, travel=900)
    b = mk(unit="M3", proc=100, travel=60)
    r = one(run([a, b]))
    assert r.values["call_processing"] == pytest.approx(40 / 60)
    assert r.first_unit == "M3"


def test_redispatch_cancelled_unit_does_not_define_response():
    first = mk(unit="M1", cancelled="Y", reason="diverted to a higher priority call")
    second = mk(unit="M3", proc=240, travel=300)
    r = one(run([first, second]))
    assert r.first_unit == "M3" and r.redispatched
    assert r.values["call_processing"] == 1.0
    assert r.values["total_response"] == pytest.approx((10 + 240 + 60 + 300) / 60)


def test_parts_need_not_add_up_after_redispatch():
    r = one(run([mk(unit="M1", cancelled="Y"), mk(unit="M3", proc=240)]))
    v = r.values
    parts = v["call_answer"] + v["call_processing"] + v["turnout"] + v["travel"]
    assert parts < v["total_response"]


def test_parts_add_up_without_redispatch():
    v = one(run([mk()])).values
    parts = v["call_answer"] + v["call_processing"] + v["turnout"] + v["travel"]
    assert parts == pytest.approx(v["total_response"])


def test_all_cancelled_incident_leaves_response_times():
    an = run([mk(cancelled="Y")])
    assert an.resps == [] and an.totals["no_arrival_incidents"] == 1
    assert an.cancellations["responses"] == 1 and an.cancellations["before_arrival"] == 1


def test_cancelled_counts_in_workload():
    an = run([mk(cancelled="Y")])
    m1 = next(u for u in an.utilization if u["unit"] == "M1")
    assert m1["responses"] == 1 and m1["cancelled"] == 1 and m1["busy_hours"] > 0


def test_cancelled_after_arrival_never_defines_response():
    r = mk(cancelled="Y")
    r["on_scene"] = r["clear"]
    an = run([r])
    assert an.resps == [] and an.cancellations["after_arrival"] == 1


def test_error_row_takes_its_incident_out():
    an = run([mk(unit="M1"), mk(unit="M99", travel=100)])
    assert an.resps == [] and an.totals["error_incidents"] == 1
    assert an.totals["clean_rows_left_out"] == 1


def test_error_incident_leaves_other_incidents_alone():
    an = run([mk(inc="A", unit="M99"), mk(inc="B")])
    assert [r.incident for r in an.resps] == ["B"]


def test_warning_row_stays():
    r = mk(cancelled="Y")
    r["cancel_reason"] = ""
    an = run([r, mk(inc="I2")])
    assert an.totals["warning_only_rows"] == 1 and an.totals["error_rows"] == 0


def test_mutual_aid_given_is_workload_only():
    an = run([mk(mutual_aid="given", zone="R1", density="rural", unit="M8")])
    assert an.resps == [] and an.totals["given_incidents"] == 1
    r1 = next(m for m in an.mutual_aid if m["zone"] == "R1")
    assert r1["given"] == 1 and r1["incidents"] == 0
    m8 = next(u for u in an.utilization if u["unit"] == "M8")
    assert m8["responses"] == 1


def test_mutual_aid_given_outside_zone_is_not_an_unknown_zone():
    # A call outside the county carries the neighbour's area code, not a county zone.
    an = run([mk(mutual_aid="given", zone="NBR", density="rural", unit="M6")])
    assert [i.rule for i in an.dataset.issues] == []
    assert an.totals["given_incidents"] == 1
    # It is counted under the home zone of the unit that went (M6 is at Station 4, zone S2).
    s2 = next(m for m in an.mutual_aid if m["zone"] == "S2")
    assert s2["given"] == 1 and not any(m["zone"] == "NBR" for m in an.mutual_aid)


def test_unknown_zone_still_flagged_when_not_given():
    an = run([mk(zone="NBR", density="rural", unit="M6")])
    assert [i.rule for i in an.dataset.issues] == ["ER008"]


def test_mutual_aid_given_table_matches_total_when_incident_has_an_error():
    # The second row of the same incident has an error, so the incident leaves; the by-zone
    # table must not still count it as given.
    rows = [mk(mutual_aid="given", zone="R1", density="rural", unit="M8"),
            mk(mutual_aid="given", zone="R1", density="rural", unit="M9", priority="urgent")]
    an = run(rows)
    assert an.totals["given_incidents"] == 0
    assert sum(m["given"] for m in an.mutual_aid) == 0


def test_mutual_aid_received_stays_in_zone_times():
    an = run([mk(mutual_aid="received", unit="MA1", zone="R2", density="rural"),
              mk(inc="I2", zone="R2", density="rural", unit="M7")])
    r2 = next(m for m in an.mutual_aid if m["zone"] == "R2")
    assert r2["received"] == 1 and r2["incidents"] == 2 and r2["received_pct"] == 50.0
    assert r2["net"] == -1


def test_outside_units_have_no_utilization_row():
    an = run([mk(mutual_aid="received", unit="MA1")])
    assert {u["unit"] for u in an.utilization}.isdisjoint({"MA1", "MA2"})


@pytest.mark.parametrize("p,cls", [(1, "emergency"), (2, "emergency"), (3, "non-emergency"),
                                   (4, "non-emergency")])
def test_class_follows_policy(p, cls):
    assert one(run([mk(priority=str(p))])).cls == cls


def test_emergency_and_non_emergency_never_pooled():
    an = run(many(12, priority="1") + [mk(inc=f"N{i}", priority="3",
                                          received=T0 + timedelta(minutes=30 + 60 * i))
                                       for i in range(12)])
    assert an.headline["emergency"]["n"] == 12 and an.headline["non-emergency"]["n"] == 12
    for dim in DIMENSIONS:
        for row in an.breakdowns[dim]:
            assert row["class"] in CLASSES


@pytest.mark.parametrize("dim", DIMENSIONS)
def test_breakdown_rows_have_every_interval_and_n(dim):
    an = run(many(12, gap_minutes=1440))
    for row in an.breakdowns[dim]:
        assert row["n"] == 12
        for iv in INTERVALS:
            assert "n" in row[iv]


def test_breakdown_order_follows_policy():
    rs = run([mk(inc="a", priority="3"), mk(inc="b", priority="1", received=T0 +
                                            timedelta(hours=1))]).resps
    assert [b["key"] for b in breakdown(rs, "priority", POLICY)] == ["1", "3"]


def test_hour_and_month_from_received():
    r = one(run([mk(received=datetime(2026, 2, 3, 14, 5))]))
    assert r.label("hour") == "14" and r.label("month") == "2026-02"


def test_percentile_suppressed_under_min_n():
    an = run(many(9))
    tr = an.headline["emergency"]["total_response"]
    assert tr["n"] == 9 and tr["p"] is None and tr["median"] is None


def test_percentile_reported_at_min_n():
    an = run(many(10))
    assert an.headline["emergency"]["total_response"]["p"] is not None


def test_policy_percentile_and_min_n_are_used():
    pol = replace(POLICY, percentile=50, min_n=2)
    an = run(many(3), pol)
    tr = an.headline["emergency"]["total_response"]
    assert tr["p"] == tr["median"]


def test_within_target_uses_priority_and_density():
    fast = mk(inc="A", travel=300)  # urban P1 travel target 6 minutes
    slow = mk(inc="B", travel=420, received=T0 + timedelta(hours=1))
    rural = mk(inc="C", travel=420, zone="R1", density="rural", unit="M8",
               received=T0 + timedelta(hours=2))
    tv = run([fast, slow, rural]).headline["emergency"]["travel"]
    assert (tv["target_n"], tv["within"], tv["pct"]) == (3, 2, 66.7)


def test_within_target_inclusive():
    tv = run([mk(travel=360)]).headline["emergency"]["travel"]
    assert tv["within"] == 1


def test_untargeted_intervals_have_no_pct():
    h = run(many(3)).headline["emergency"]
    assert "pct" not in h["on_scene"] and "pct" in h["total_response"]


def test_split_hours():
    parts = _split_hours(datetime(2026, 1, 6, 8, 50), datetime(2026, 1, 6, 10, 10))
    assert [(h, round(m)) for _, h, m in parts] == [(8, 10), (9, 60), (10, 10)]


def test_split_hours_over_midnight():
    parts = _split_hours(datetime(2026, 1, 6, 23, 30), datetime(2026, 1, 7, 0, 30))
    assert [(d.day, h) for d, h, _ in parts] == [(6, 23), (7, 0)]


def test_utilization_exact():
    # one day, M1 on duty 24 h; one response dispatched 08:01:10, clear 08:22:10.
    an = run([mk(answer=10, proc=60, turnout=60, travel=300, clear=900)])
    m1 = next(u for u in an.utilization if u["unit"] == "M1")
    assert m1["duty_hours"] == 24.0 and m1["busy_hours"] == pytest.approx(0.35, abs=0.06)
    assert m1["uhu"] == pytest.approx(21 / 1440, abs=1e-3)
    assert m1["hours"][8]["uhu"] == pytest.approx(21 / 60, abs=1e-3)


def test_utilization_flags_hours_above_policy():
    rows = [mk(inc=f"I{d}", received=datetime(2026, 1, 6 + d, 8, 0), clear=40 * 60)
            for d in range(3)]
    m1 = next(u for u in run(rows).utilization if u["unit"] == "M1")
    assert "08" in m1["flagged_hours"] and m1["hours"][8]["flag"]


def test_utilization_threshold_from_policy():
    rows = [mk(received=datetime(2026, 1, 6, 8, 0), clear=40 * 60)]
    loose = replace(POLICY, uhu_flag=0.99)
    m1 = next(u for u in run(rows, loose).utilization if u["unit"] == "M1")
    assert m1["flagged_hours"] == []


def test_peak_unit_off_duty_minutes_kept_apart():
    r = mk(unit="M2", received=datetime(2026, 1, 6, 19, 50), clear=1800)
    m2 = next(u for u in run([r]).utilization if u["unit"] == "M2")
    assert m2["off_duty_hours"] > 0 and m2["hours"][20]["uhu"] is None
    assert m2["duty_hours"] == 12.0


def test_cancellation_reasons_counted():
    rows = [mk(inc="A", cancelled="Y", reason="cancelled by caller"),
            mk(inc="B", cancelled="Y", reason="cancelled by caller",
               received=T0 + timedelta(hours=1))]
    reasons = run(rows).cancellations["reasons"]
    assert reasons == [{"reason": "cancelled by caller", "n": 2}]


def _story_rows(rise_after=None, move=True):
    """Zone R2 priority 1 calls: travel 8 minutes before 2026-02-16, 18 after."""
    rows = []
    for i in range(60):
        when = datetime(2026, 2, 1) + timedelta(days=i // 2, hours=6 * (i % 2) + 3)
        late = when.date() >= datetime(2026, 2, 16).date()
        travel = (18 if late else 8) * 60 + (i % 5) * 20
        rows.append(mk(inc=f"S{i}", unit="M6", zone="R2", density="rural", received=when,
                       travel=travel))
        rows.append(mk(inc=f"O{i}", unit="M1", zone="U1", density="urban",
                       received=when + timedelta(hours=1), travel=300 + (i % 4) * 15))
    head = "unit,type,station,zone,on_duty,start,end\n"
    if move:
        units = (head + "M1,ALS,Station 1,U1,00:00-24:00,,\nM6,BLS,Station 4,S2,00:00-24:00,,\n"
                 "M7,ALS,Station 6,R2,00:00-24:00,,2026-02-15\n"
                 "M7,ALS,Station 3,S1,00:00-24:00,2026-02-16,\n")
    else:
        units = head + "M1,ALS,Station 1,U1,00:00-24:00,,\nM6,BLS,Station 4,S2,00:00-24:00,,\n"
    from ems_response import demo

    return parse_rows(rows, POLICY, parse_units(units), parse_zones(demo.zones_csv(), POLICY))


def test_story_found_from_data():
    an = analyze(_story_rows(), POLICY)
    s = an.story
    assert s["zone"] == "R2" and s["date"] == "2026-02-16" and s["priority"] == 1
    assert s["median_after"] - s["median_before"] >= 10


def test_story_names_the_unit_move_from_units_file():
    s = analyze(_story_rows(), POLICY).story
    assert s["move"]["unit"] == "M7" and s["move"]["from_zone"] == "R2"
    assert "M7" in s["text"] and "Station 6" in s["text"]


def test_story_without_a_move_still_reports_the_rise():
    s = analyze(_story_rows(move=False), POLICY).story
    assert s["zone"] == "R2" and s["move"] is None and "units file" not in s["text"]


def test_story_says_other_zones_did_not_move():
    s = analyze(_story_rows(), POLICY).story
    assert s["others_p_before"] is not None and "All other zones pooled" in s["text"]
    # A pooled figure cannot show that every zone stayed flat, so the text never says so.
    assert "the change is local" not in s["text"]


def test_story_names_a_neighbour_that_slowed_too():
    d = _story_rows()
    extra = []
    for i in range(40):
        when = datetime(2026, 2, 1) + timedelta(days=i // 2 + 0.5 * (i % 2), hours=1)
        late = when.date() >= datetime(2026, 2, 16).date()
        extra.append(mk(inc=f"N{i}", unit="M8", zone="R1", density="rural", received=when,
                        travel=(13 if late else 9) * 60 + (i % 3) * 20))
    from ems_response import demo

    rows = [r.raw for r in d.rows] + extra
    d2 = parse_rows(rows, POLICY, parse_units(demo.units_csv()),
                    parse_zones(demo.zones_csv(), POLICY))
    assert d2.issues == []
    s = analyze(d2, POLICY).story
    assert s["zone"] == "R2" and s["next_zone"]["zone"] == "R1"
    assert s["next_zone"]["rise"] >= 3
    assert f"R1 rose most, from {s['next_zone']['p_before']:g}" in s["text"]


def test_no_story_when_flat():
    assert find_story(run(many(80, gap_minutes=600)).resps, ds([]), POLICY) is None


def test_story_threshold_from_policy():
    d = _story_rows()
    assert analyze(d, replace(POLICY, story_min_rise=30)).story is None


def test_story_needs_min_side():
    d = _story_rows()
    assert analyze(d, replace(POLICY, story_min_side=40)).story is None


def test_trend_bins_follow_policy():
    an = analyze(_story_rows(), replace(POLICY, trend_bin_days=7))
    assert an.trend["bin_days"] == 7 and an.trend["zone"] == "R2"
    starts = [b["start"] for b in an.trend["bins"]]
    assert starts == sorted(starts) and len(starts) >= 4


def test_trend_bins_show_n_even_when_suppressed():
    an = analyze(_story_rows(), replace(POLICY, trend_bin_days=2, min_n=50))
    assert all(b["zone"]["p"] is None and "n" in b["zone"] for b in an.trend["bins"])


def test_zone_month_table():
    an = analyze(_story_rows(), POLICY)
    r2 = next(z for z in an.zone_month if z["zone"] == "R2")
    assert [c["month"] for c in r2["months"]] == ["2026-02", "2026-03"]


def test_empty_input():
    an = run([])
    assert an.resps == [] and an.story is None and an.utilization == []
    assert an.totals["first_day"] == "" and an.trend["bins"] == []


def test_totals_add_up():
    rows = [mk(inc="A"), mk(inc="B", unit="M99"), mk(inc="C", cancelled="Y"),
            mk(inc="D", mutual_aid="given", zone="R1", density="rural", unit="M8")]
    t = run(rows).totals
    assert t["incidents"] == 4 and t["analyzed"] == 1
    assert t["analyzed"] + t["error_incidents"] + t["given_incidents"] + \
        t["no_arrival_incidents"] == t["incidents"]
