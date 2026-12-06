# ems-response

[![ci](https://github.com/chasebuilds/ems-response/actions/workflows/ci.yml/badge.svg)](https://github.com/chasebuilds/ems-response/actions) ![python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue) ![license MIT](https://img.shields.io/badge/license-MIT-green)

EMS response time analytics, run on a CAD (computer-aided dispatch) export with one row per
unit response: call received, answered, dispatched, en route, on scene, patient contact,
transport, at hospital and clear. It measures every incident once, from its first unit on scene,
splits the response into call answer, call processing, turnout and travel, and reports the 90th
percentile (with n, always) and the percent within a local target by priority, zone, density,
hour and month. Emergency (lights and sirens) and non-emergency calls are kept apart everywhere.
It works out unit hour utilization per unit and hour of day, mutual aid given and received by
zone, what cancelled and re-dispatched responses cost in workload, and finds a sustained rise in
travel time in one zone together with the unit move that explains it. Eleven data-quality rules
`ER001` to `ER011` say what is wrong with a row and where. The output is text, JSON, CSV, and a
single-file HTML report with inline SVG charts, tabs, and light and dark themes.

**Who it's for:** EMS operations analysts, dispatch and quality managers, and county planners who
have a CAD export and want to see where response time goes, and which rows cannot be trusted,
before building a dashboard or a deployment plan.

**All data in this repository is synthetic.** The demo comes from a seeded generator in the
repo and describes Synthetic County (fictional): invented zones, stations, units and calls. No
real agency, place, address, person or patient is described, the files have no patient or
caller columns at all, and no protected health information (PHI) is used, stored or needed. Do
not put real CAD data into the demo folders, an issue or a pull request.

**Targets are local policy examples, not a standard.** The interval definitions are modeled
on common NFPA 1710 / 1221-style intervals, but every minute target, the 90th percentile, the minimum group
size and the utilization flag in `policy.toml` are numbers a made-up agency might choose. This
tool does not measure or claim compliance with NFPA 1710, NFPA 1221 or any other standard. Edit
the file to match your own agency.

![Overview of the ems-response report, light theme](docs/overview-light.png)

![Priority 1 travel trend for the story zone, dark theme](docs/trend-dark.png)

[Live example report](https://chasebuilds.github.io/ems-response/example-report.html) (the committed demo, rendered from synthetic data).

## What it answers

Numbers below are from the committed synthetic demo (`examples/demo/incidents.csv`, 84 days,
seven zones, ten county units and two outside units).

- How clean is the feed? 4,783 rows describe 4,243 incidents; 31 findings (25 error, 6 warning) sit on 31 rows. Every rule fires exactly the number of times the generator planted it, and nothing else fires.
- How fast are we? 2,203 emergency incidents have a total response p90 of 17 minutes (81.4% within target); 1,867 non-emergency incidents have a p90 of 21.1 minutes (98.0% within target). The two are never pooled.
- Where is it slowest? Emergency calls in zone R2 make target 66.9% of the time, the lowest of any zone, and the rural emergency total response p90 is 23.3 minutes against 11.2 in urban zones.
- What changed, and when? Priority 1 travel in zone R2 rose from a p90 of 17.4 minutes to 25.7 minutes from 2026-02-17, while all other zones pooled went from 11.8 to 11; the neighbour that slowed most, R1, went from 14.9 to 17.9. The units file shows unit M7 moving out of R2 to Station 3 on 2026-02-16. The code finds both; neither is hard-coded.
- How busy are the units? The busiest, M1, is committed 0.324 of its on-duty time, and 18 unit-hours of the day run above the 0.40 example flag, 9 of them M1's daytime hours.
- Who covers whom? 47 incidents in the county were answered by an outside unit (mutual aid received), and county units answered 35 calls outside it (mutual aid given).
- What do cancellations cost? 227 responses were cancelled before arrival, 14.3 committed unit hours that count in workload but never in response times: 108 on incidents re-dispatched to another unit, and 119 on the 113 incidents where no unit arrived.

- Stdlib only at runtime (Python 3.11+). No dependencies.
- 749 tests (the suite collects 749 when this was written), ruff clean.
- Everything is deterministic: the generator is seeded with `random.Random(int)` and every check is plain code.
- Related: [readmit-lab](https://github.com/chasebuilds/readmit-lab), hospital readmissions, and
  [ed-flow](https://github.com/chasebuilds/ed-flow), ED throughput analytics, built the same way.

## Quickstart

```text
pip install -e ".[dev]"
ems-response demo examples/demo
ems-response check examples/demo/incidents.csv
ems-response check examples/demo/incidents.csv --rule ER005
ems-response report examples/demo/incidents.csv
ems-response report examples/demo/incidents.csv --format html -o report.html
ems-response report examples/demo/incidents.csv --format json
ems-response policy -o my-policy.toml
ems-response report incidents.csv --units units.csv --zones zones.csv --policy my-policy.toml
ems-response rules
```

`check` exits 1 when any error-level finding exists. `units.csv` and `zones.csv` are read from
the incidents file's folder unless `--units` or `--zones` says otherwise. The HTML report opens a
tab from the query string, such as `report.html?tab=units&theme=dark`.

## Input

`incidents.csv` has one row per unit response. Required columns: `incident, unit, priority,
zone, density, received, answered, dispatched, en_route, on_scene, clear`. Optional:
`patient_contact, transport, at_hospital` (transport is when the unit left the scene),
`mutual_aid` (blank, `given` or `received`; a `given` row is a call outside the county, so its
zone need not be in `zones.csv`), `cancelled` (Y or N) and `cancel_reason`. Priority
is a number from the policy (1 to 4 in the example). Timestamps are `YYYY-MM-DDTHH:MM:SS` (a
space works too, seconds are optional, no time zones).

`units.csv` has `unit, type (ALS or BLS), station, zone, on_duty, start, end`: one row per unit
and station period, so a unit that moves has two rows. `on_duty` is a clock span such as
`08:00-20:00`; blank marks an outside agency's unit. `zones.csv` has `zone, name, density`.

## Definitions

| Term | Meaning |
| --- | --- |
| call_answer | answered minus received |
| call_processing | the first dispatch of any unit minus answered |
| turnout | en route minus dispatched, for the first unit on scene |
| travel | on scene minus en route, for the first unit on scene |
| total_response | the first on scene minus received |
| on_scene | transport (left scene) minus on scene for the transporting unit, or clear minus on scene when nobody transports |
| transport | at hospital minus transport |
| hospital_wall | clear minus at hospital (hospital wall time) |
| incident | one incident id. With several units the first unit on scene defines the response, so the incident counts once. After a re-dispatch the parts need not add up to the total, because call processing ends at the first dispatch |
| emergency | a priority listed in `emergency_priorities` (1 and 2, lights and sirens, in the example). Emergency and non-emergency are reported side by side and never pooled in one number |
| percentile | the 90th percentile by linear interpolation between the closest ranks (R type 7, NumPy default, Excel PERCENTILE.INC): position `h = (n - 1) * p / 100`, value `x[floor(h)] + (h - floor(h)) * (x[floor(h) + 1] - x[floor(h)])`. A group with fewer than `min_n` (10) values shows a dash instead of a percentile; n is always shown |
| within target | the interval is less than or equal to the policy target for the incident's priority and density |
| unit hour utilization | time based: committed time (dispatch to clear, cancelled responses included) divided by on-duty time (some agencies count transports per unit hour instead), per unit and per clock hour over the whole period. Committed time in an off-duty hour is reported apart |
| mutual aid | received: an outside unit answered a call in the county (it stays in the zone's response times, by the call's zone). Given: a county unit answered a call outside it (workload only, counted under the unit's home zone that day) |
| cancelled | a cancelled response never defines a response time, even if it reached the scene, but its committed time counts in unit workload. An incident whose every unit was cancelled leaves the response statistics |
| story | the zone whose priority 1 median travel rises most across one date, with at least 20 incidents on each side and a rise of at least 3 minutes. A unit whose station changed within 3 days of that date, into or out of the zone, is named from the units file |
| hour, month | taken from the call received time |
| clock | timestamps are local wall-clock times with no time zone. An interval across a daylight saving change is off by an hour; convert to one zone first |

A row with an error finding leaves the analysis, and its whole incident leaves the response
statistics, because the first unit on scene can no longer be known. A row with only a warning
stays. Every finding is listed in `issues.csv` and on the Issues tab.

## Rules

| Rule | Severity | What it flags |
| --- | --- | --- |
| ER001 | error | Duplicate incident id: the same unit twice on one incident, or the id reused for a different call (the later row) |
| ER002 | error | Call-taking timestamps out of order (answered before received, dispatched before answered) |
| ER003 | error | Missing on-scene time on a response that was not cancelled |
| ER004 | error | Negative unit interval (a unit step before the one it follows) |
| ER005 | warning | Midnight crossing corrected: a step past midnight carried the previous date and was moved one day forward |
| ER006 | error | Implausible travel time (under 0.25 or over 60 minutes in the example policy) |
| ER007 | error | Unknown unit, or a unit not in service on that date |
| ER008 | error | Unknown zone |
| ER009 | error | Missing required timestamp, or half of a transport |
| ER010 | error | Unreadable value (timestamp, priority, density, flag, blank incident id) |
| ER011 | warning | Cancelled without a reason |

## Scope

This is an analytics sketch built from general knowledge of how EMS agencies track response
times. It is not a CAD system, not a deployment or posting plan, not a compliance audit against
NFPA 1710 or 1221, and not a substitute for your agency's own interval definitions.

## Development

```text
python -m venv .venv
.venv/bin/pip install -e ".[dev]"     # on Windows: .venv\Scripts\pip
ruff check .
python -m pytest
```

The tests also run without installing: `pyproject.toml` puts `src` on the path, and the tests
that start `python -m ems_response` set `PYTHONPATH` for the child. The demo is regenerated byte
for byte by `ems-response demo examples/demo`; a test compares it with the committed files, and
`docs/example-report.html` is the same file as `examples/demo/out/report.html`.
