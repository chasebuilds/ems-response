"""README claims are backed by real output: demo numbers, links, counts, rule table."""

import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from ems_response import demo
from ems_response.analysis import analyze
from ems_response.loader import load_text
from ems_response.policy import default_policy
from ems_response.rules import RULES

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
FLAT = " ".join(README.split())
POLICY = default_policy()
DS = load_text(demo.incidents_csv(), POLICY, demo.units_csv(), demo.zones_csv())
AN = analyze(DS, POLICY)
T = AN.totals


def f(v):
    return f"{v:g}"


def test_first_line():
    assert README.splitlines()[0] == "# ems-response"


def test_badge_line_is_second_block():
    badge = README.split("\n\n")[1]
    assert badge.startswith("[![ci](https://github.com/chasebuilds/ems-response/actions/"
                            "workflows/ci.yml/badge.svg)](https://github.com/chasebuilds/"
                            "ems-response/actions)")


def test_top_section_order():
    order = ["**Who it's for:**", "**All data in this repository is synthetic.**",
             "**Targets are local policy examples, not a standard.**",
             "![Overview of the ems-response report, light theme](docs/overview-light.png)",
             "(docs/trend-dark.png)",
             "[Live example report](https://chasebuilds.github.io/ems-response/"
             "example-report.html)", "## What it answers"]
    at = [README.index(s) for s in order]
    assert at == sorted(at)


def test_who_its_for():
    who = README.split("**Who it's for:**")[1].split("\n\n")[0].lower()
    assert "ems operations analysts" in who and "dispatch" in who


def test_related_repos_line():
    assert "[readmit-lab](https://github.com/chasebuilds/readmit-lab)" in README
    assert "[ed-flow](https://github.com/chasebuilds/ed-flow)" in README


def test_never_claims_compliance():
    assert "does not measure or claim compliance" in FLAT and "NFPA 1710" in FLAT


def test_fictional_county_and_no_phi():
    assert "Synthetic County (fictional)" in FLAT
    assert "protected health information" in FLAT and "no real agency" in FLAT.lower()


def test_feed_claim():
    assert f"{T['rows']:,} rows describe {T['incidents']:,} incidents; {T['issues']} findings " \
        f"({T['errors']} error, {T['warnings']} warning) sit on {T['flagged_rows']} rows" in FLAT


def test_every_rule_fires_exactly_planted():
    assert dict(Counter(i.rule for i in DS.issues)) == demo.PLANTED


def test_headline_claims_are_split_by_class():
    e, n = AN.headline["emergency"], AN.headline["non-emergency"]
    assert f"{e['n']:,} emergency incidents have a total response p90 of " \
        f"{f(e['total_response']['p'])} minutes ({e['total_response']['pct']}% within target)" \
        in FLAT
    assert f"{n['n']:,} non-emergency incidents have a p90 of {f(n['total_response']['p'])} " \
        f"minutes ({n['total_response']['pct']}% within target)" in FLAT


def test_slowest_zone_claim():
    em = [b for b in AN.breakdowns["zone"] if b["class"] == "emergency"]
    low = min(em, key=lambda b: b["total_response"]["pct"])
    assert low["key"] == "R2"
    assert f"zone R2 make target {low['total_response']['pct']}% of the time" in FLAT
    dens = {b["key"]: b for b in AN.breakdowns["density"] if b["class"] == "emergency"}
    assert f"total response p90 is {f(dens['rural']['total_response']['p'])} minutes against " \
        f"{f(dens['urban']['total_response']['p'])} in urban" in FLAT


def test_story_claim():
    s = AN.story
    assert f"rose from a p90 of {f(s['p_before'])} minutes to {f(s['p_after'])} minutes from " \
        f"{s['date']}" in FLAT
    assert f"unit {s['move']['unit']} moving out of {s['zone']}" in FLAT
    assert f"on {s['move']['date']}" in FLAT


def test_utilization_claim():
    top = max(AN.utilization, key=lambda u: u["uhu"])
    flagged = sum(len(u["flagged_hours"]) for u in AN.utilization)
    assert f"The busiest, {top['unit']}, is committed {top['uhu']:.3f}" in FLAT
    assert f"{flagged} unit-hours of the day run above the {POLICY.uhu_flag:.2f}" in FLAT
    m1 = next(u for u in AN.utilization if u["unit"] == "M1")
    assert f"{len(m1['flagged_hours'])} of them M1's daytime hours" in FLAT


def test_mutual_aid_claim():
    rec = sum(m["received"] for m in AN.mutual_aid)
    assert f"{rec} incidents in the county were answered by an outside unit" in FLAT
    assert f"answered {T['given_incidents']} calls outside it" in FLAT


def test_cancellation_claim():
    c = AN.cancellations
    assert f"{c['responses']} responses were cancelled before arrival, " \
        f"{f(c['busy_hours'])} committed unit hours" in FLAT
    assert f"{c['on_redispatched']} on incidents re-dispatched to another unit, and " \
        f"{c['on_no_arrival']} on the {c['no_arrival_incidents']} incidents where no unit " \
        "arrived" in FLAT
    assert c["responses"] == c["before_arrival"]
    # The README splits responses, so the parts must add up to the total it states.
    assert c["on_redispatched"] + c["on_no_arrival"] == c["responses"]


def test_story_claim_names_pooled_and_next_zone():
    s = AN.story
    assert f"all other zones pooled went from {f(s['others_p_before'])} to " \
        f"{f(s['others_p_after'])}" in FLAT
    nz = s["next_zone"]
    assert f"slowed most, {nz['zone']}, went from {f(nz['p_before'])} to {f(nz['p_after'])}" \
        in FLAT
    assert "every other zone stayed" not in FLAT


def test_demo_span_claim():
    assert f"{demo.DAYS} days, seven zones" in FLAT and len(demo.ZONES) == 7


def _collected():
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        p for p in (str(ROOT / "src"), os.environ.get("PYTHONPATH")) if p)}
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p",
                        "no:cacheprovider", str(ROOT / "tests")], capture_output=True, text=True,
                       cwd=ROOT, check=False, env=env)
    m = re.search(r"(\d+) tests? collected", r.stdout)
    assert m, r.stdout[-500:]
    return int(m.group(1))


def test_test_count_line_form_and_truth():
    m = re.search(r"- (\d+) tests \(the suite collects (\d+) when this was written\), ruff "
                  r"clean\.", README)
    assert m and m.group(1) == m.group(2)
    stated = int(m.group(1))
    assert stated >= 700 and _collected() == stated


@pytest.mark.parametrize("rid", list(RULES))
def test_rule_table_matches_rules(rid):
    m = re.search(rf"\| {rid} \| (\w+) \| (.+?) \|", README)
    assert m and m.group(1) == RULES[rid].severity


def test_rule_range_stated():
    assert "`ER001` to `ER011`" in FLAT


@pytest.mark.parametrize("cmd", ["demo", "check", "report", "policy", "rules"])
def test_quickstart_commands_exist(cmd):
    assert f"ems-response {cmd}" in README


def test_definitions_name_the_percentile_method():
    assert "R type 7" in README and "PERCENTILE.INC" in README and "`min_n` (10)" in README


@pytest.mark.parametrize("name", ["incidents.csv", "units.csv", "zones.csv", "policy.toml",
                                  "out/report.html"])
def test_committed_example_paths_exist(name):
    assert (ROOT / "examples" / "demo" / name).exists()


def test_readme_input_columns_match_the_loader():
    from ems_response.loader import REQUIRED_COLUMNS

    section = README.split("## Input")[1].split("## Definitions")[0]
    for col in REQUIRED_COLUMNS:
        assert col in section


@pytest.mark.parametrize("term", ["call_answer", "call_processing", "turnout", "travel",
                                  "total_response", "on_scene", "transport", "hospital_wall",
                                  "incident", "emergency", "percentile", "within target",
                                  "unit hour utilization", "mutual aid", "cancelled", "story"])
def test_definitions_table_has_term(term):
    assert f"| {term} |" in README


def test_scope_section():
    assert "not a compliance audit against NFPA 1710 or 1221" in FLAT
