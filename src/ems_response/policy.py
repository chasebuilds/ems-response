"""The local policy: priorities, targets, thresholds and the story finder, read from TOML.

Every number in the policy is an example of a local rule an EMS agency might set. The interval
definitions are modeled on common NFPA 1710 / 1221-style intervals, but no target here is
taken from a standard, and meeting one says nothing about compliance with any standard.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

TARGETED = ("call_answer", "call_processing", "turnout", "travel", "total_response")

POLICY_TOML = """\
# ems-response policy. These are LOCAL POLICY EXAMPLES for a made-up EMS agency in
# Synthetic County (fictional). The interval definitions are modeled on common NFPA 1710 /
# 1221-style intervals, but no number below comes from a standard, and meeting these targets says
# nothing about compliance with one. Edit them to match your own agency.

[policy]
name = "Example local response policy"
# Priorities answered with lights and sirens. They are never pooled with the others.
emergency_priorities = [1, 2]
priorities = [1, 2, 3, 4]
# The percentile reported for every interval, and the smallest group it is shown for.
percentile = 90
min_n = 10
# Travel outside this range (minutes) is implausible (ER006).
min_travel_minutes = 0.25
max_travel_minutes = 60
# A step that is earlier than the step before it by almost a day is read as a midnight
# crossing (ER005) when adding one day leaves a gap of at most this many hours.
midnight_fix_hours = 6
# Unit hour utilization above this share of on-duty time is flagged.
uhu_flag = 0.40
# Story finder: the priority it watches, the smallest group on each side of the split date,
# the smallest rise in median travel (minutes) worth reporting, and how many days from the
# split a unit move may be to be named as the likely cause.
story_priority = 1
story_min_side = 20
story_min_rise = 3
story_link_days = 3
# Days per bin on the trend chart.
trend_bin_days = 14

[densities]
names = ["urban", "suburban", "rural"]

# Targets in minutes. A number applies to every priority and density; a table can give one per
# priority, and each of those can be a table by density.
[targets]
call_answer = 0.25

[targets.call_processing]
1 = 1.0
2 = 1.0
3 = 2.0
4 = 2.0

[targets.turnout]
1 = 1.0
2 = 1.0
3 = 2.0
4 = 2.0

[targets.travel]
1 = { urban = 6, suburban = 8, rural = 14 }
2 = { urban = 8, suburban = 10, rural = 16 }
3 = { urban = 15, suburban = 18, rural = 25 }
4 = { urban = 20, suburban = 25, rural = 30 }

[targets.total_response]
1 = { urban = 9, suburban = 11, rural = 17 }
2 = { urban = 11, suburban = 14, rural = 20 }
3 = { urban = 20, suburban = 24, rural = 32 }
4 = { urban = 28, suburban = 32, rural = 40 }
"""


class PolicyError(ValueError):
    """The policy file is unreadable or inconsistent."""


@dataclass(frozen=True)
class Policy:
    name: str
    emergency_priorities: tuple[int, ...]
    priorities: tuple[int, ...]
    percentile: float
    min_n: int
    min_travel_minutes: float
    max_travel_minutes: float
    midnight_fix_hours: float
    uhu_flag: float
    story_priority: int
    story_min_side: int
    story_min_rise: float
    story_link_days: int
    trend_bin_days: int
    densities: tuple[str, ...]
    # interval -> priority -> density -> minutes
    targets: dict[str, dict[int, dict[str, float]]] = field(default_factory=dict)

    def emergency(self, priority: int) -> bool:
        return priority in self.emergency_priorities

    def target(self, interval: str, priority: int, density: str) -> float | None:
        return self.targets.get(interval, {}).get(priority, {}).get(density)

    @property
    def plabel(self) -> str:
        return f"p{self.percentile:g}"


def _num(table: dict[str, Any], key: str, default: float, lo: float = 0.0) -> float:
    v = table.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= lo:
        raise PolicyError(f"policy.{key} must be a number greater than {lo:g}")
    return float(v)


def _int(table: dict[str, Any], key: str, default: int) -> int:
    v = table.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        raise PolicyError(f"policy.{key} must be a whole number of at least 1")
    return v


def _int_list(table: dict[str, Any], key: str, default: list[int]) -> tuple[int, ...]:
    v = table.get(key, default)
    if (not isinstance(v, list) or not v
            or not all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in v)):
        raise PolicyError(f"policy.{key} must be a non-empty list of positive whole numbers")
    if len(set(v)) != len(v):
        raise PolicyError(f"policy.{key} has a duplicate")
    return tuple(v)


def _minutes(v: Any, where: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        raise PolicyError(f"{where} must be a number of minutes greater than zero")
    return float(v)


def _by_density(v: Any, densities: tuple[str, ...], where: str) -> dict[str, float]:
    if isinstance(v, dict):
        out = {}
        for k, m in v.items():
            d = str(k).strip().lower()
            if d not in densities:
                raise PolicyError(f"{where} names density {k}, which is not in densities.names")
            out[d] = _minutes(m, f"{where}.{k}")
        return out
    m = _minutes(v, where)
    return dict.fromkeys(densities, m)


def _targets(raw: Any, priorities: tuple[int, ...],
             densities: tuple[str, ...]) -> dict[str, dict[int, dict[str, float]]]:
    if not isinstance(raw, dict):
        raise PolicyError("[targets] must be a table")
    out: dict[str, dict[int, dict[str, float]]] = {}
    for name, v in raw.items():
        if name not in TARGETED:
            raise PolicyError(f"targets.{name} is not one of {', '.join(TARGETED)}")
        where = f"targets.{name}"
        if isinstance(v, dict):
            per: dict[int, dict[str, float]] = {}
            for k, pv in v.items():
                try:
                    p = int(k)
                except ValueError as e:
                    raise PolicyError(f"{where} key {k!r} is not a priority number") from e
                if p not in priorities:
                    raise PolicyError(f"{where} names priority {p}, which is not in priorities")
                per[p] = _by_density(pv, densities, f"{where}.{k}")
            out[name] = per
        else:
            m = _minutes(v, where)
            out[name] = {p: dict.fromkeys(densities, m) for p in priorities}
    return out


def parse_policy(data: dict[str, Any]) -> Policy:
    pol = data.get("policy", {})
    if not isinstance(pol, dict):
        raise PolicyError("[policy] must be a table")
    priorities = _int_list(pol, "priorities", [1, 2, 3, 4])
    emergency = _int_list(pol, "emergency_priorities", [1, 2])
    for p in emergency:
        if p not in priorities:
            raise PolicyError(f"emergency priority {p} is not in policy.priorities")
    if set(emergency) == set(priorities):
        raise PolicyError("at least one priority must be non-emergency")
    pc = _num(pol, "percentile", 90)
    if pc >= 100:
        raise PolicyError("policy.percentile must be below 100")
    lo, hi = _num(pol, "min_travel_minutes", 0.25), _num(pol, "max_travel_minutes", 60)
    if lo >= hi:
        raise PolicyError("policy.min_travel_minutes must be below max_travel_minutes")
    mfh = _num(pol, "midnight_fix_hours", 6)
    if mfh >= 24:
        raise PolicyError("policy.midnight_fix_hours must be below 24")
    uhu = _num(pol, "uhu_flag", 0.4)
    if uhu > 1:
        raise PolicyError("policy.uhu_flag must be a share between 0 and 1")
    sp = _int(pol, "story_priority", 1)
    if sp not in priorities:
        raise PolicyError("policy.story_priority must be one of policy.priorities")
    dens = data.get("densities", {}).get("names")
    if (not isinstance(dens, list) or not dens
            or not all(isinstance(x, str) and x.strip() for x in dens)):
        raise PolicyError("densities.names must be a non-empty list of strings")
    densities = tuple(x.strip().lower() for x in dens)
    if len(set(densities)) != len(densities):
        raise PolicyError("densities.names has a duplicate")
    return Policy(
        name=str(pol.get("name", "local policy")), emergency_priorities=emergency,
        priorities=priorities, percentile=pc, min_n=_int(pol, "min_n", 10),
        min_travel_minutes=lo, max_travel_minutes=hi, midnight_fix_hours=mfh, uhu_flag=uhu,
        story_priority=sp, story_min_side=_int(pol, "story_min_side", 20),
        story_min_rise=_num(pol, "story_min_rise", 3),
        story_link_days=_int(pol, "story_link_days", 3),
        trend_bin_days=_int(pol, "trend_bin_days", 14), densities=densities,
        targets=_targets(data.get("targets", {}), priorities, densities))


def load_policy_text(text: str) -> Policy:
    try:
        return parse_policy(tomllib.loads(text))
    except tomllib.TOMLDecodeError as e:
        raise PolicyError(f"policy is not valid TOML: {e}") from e


def load_policy(path: str | Path | None) -> Policy:
    if path is None:
        return default_policy()
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise PolicyError(f"cannot read policy {path}: {e}") from e
    return load_policy_text(text)


def default_policy() -> Policy:
    return load_policy_text(POLICY_TOML)
