import pytest

from ems_response.policy import (
    POLICY_TOML,
    TARGETED,
    PolicyError,
    default_policy,
    load_policy,
    load_policy_text,
)

P = default_policy()


def test_default_values():
    assert P.emergency_priorities == (1, 2) and P.priorities == (1, 2, 3, 4)
    assert P.percentile == 90 and P.min_n == 10 and P.uhu_flag == 0.4
    assert P.densities == ("urban", "suburban", "rural") and P.plabel == "p90"


def test_policy_says_local_examples_not_compliance():
    head = POLICY_TOML.split("[policy]")[0].lower()
    assert "local policy examples" in head and "nothing about compliance" in head
    assert "synthetic county (fictional)" in head


@pytest.mark.parametrize("iv", TARGETED)
@pytest.mark.parametrize("pr", [1, 2, 3, 4])
@pytest.mark.parametrize("dens", ["urban", "suburban", "rural"])
def test_every_target_cell_is_set(iv, pr, dens):
    assert P.target(iv, pr, dens) > 0


def test_targets_grow_with_rurality():
    for pr in (1, 2, 3, 4):
        u, s, r = (P.target("total_response", pr, d) for d in ("urban", "suburban", "rural"))
        assert u < s < r


def test_emergency_targets_are_tighter():
    for d in P.densities:
        assert P.target("travel", 1, d) < P.target("travel", 3, d)


def test_number_target_applies_everywhere():
    p = load_policy_text(POLICY_TOML.replace("call_answer = 0.25", "call_answer = 0.5"))
    assert all(p.target("call_answer", pr, d) == 0.5 for pr in p.priorities for d in p.densities)


def test_unknown_interval_is_none():
    assert P.target("hospital_wall", 1, "urban") is None


def test_emergency_helper():
    assert P.emergency(1) and P.emergency(2) and not P.emergency(3)


def bad(old, new):
    assert old in POLICY_TOML, old
    return POLICY_TOML.replace(old, new, 1)


@pytest.mark.parametrize("text,msg", [
    (bad("emergency_priorities = [1, 2]", "emergency_priorities = [1, 5]"), "not in"),
    (bad("emergency_priorities = [1, 2]", "emergency_priorities = [1, 2, 3, 4]"),
     "non-emergency"),
    (bad("emergency_priorities = [1, 2]", "emergency_priorities = []"), "non-empty"),
    (bad("priorities = [1, 2, 3, 4]", "priorities = [1, 1, 2, 3]"), "duplicate"),
    (bad("percentile = 90", "percentile = 100"), "below 100"),
    (bad("percentile = 90", "percentile = 0"), "greater than"),
    (bad("min_n = 10", "min_n = 0"), "at least 1"),
    (bad("min_n = 10", "min_n = 2.5"), "whole number"),
    (bad("max_travel_minutes = 60", "max_travel_minutes = 0.1"), "below max"),
    (bad("midnight_fix_hours = 6", "midnight_fix_hours = 30"), "below 24"),
    (bad("uhu_flag = 0.40", "uhu_flag = 1.5"), "between 0 and 1"),
    (bad("uhu_flag = 0.40", "uhu_flag = true"), "number"),
    (bad("story_priority = 1", "story_priority = 7"), "story_priority"),
    (bad('names = ["urban", "suburban", "rural"]', "names = []"), "densities"),
    (bad('names = ["urban", "suburban", "rural"]', 'names = ["urban", "URBAN"]'), "duplicate"),
    (bad("call_answer = 0.25", "call_answer = -1"), "greater than zero"),
    (bad("call_answer = 0.25", "call_wait = 1"), "not one of"),
    (bad("1 = { urban = 6, suburban = 8, rural = 14 }", "1 = { metro = 6 }"), "density"),
    (bad("1 = { urban = 6, suburban = 8, rural = 14 }", "9 = 6"), "priority 9"),
    (bad("1 = { urban = 6, suburban = 8, rural = 14 }", "x = 6"), "priority number"),
    ("[policy\n", "TOML"),
    ("policy = 3\n", "table"),
])
def test_bad_policy(text, msg):
    with pytest.raises(PolicyError, match=msg):
        load_policy_text(text)


def test_load_none_is_default():
    assert load_policy(None) == P


def test_load_missing_file(tmp_path):
    with pytest.raises(PolicyError, match="cannot read"):
        load_policy(tmp_path / "nope.toml")


def test_load_from_file(tmp_path):
    f = tmp_path / "p.toml"
    f.write_text(POLICY_TOML.replace("min_n = 10", "min_n = 5"), encoding="utf-8")
    assert load_policy(f).min_n == 5
