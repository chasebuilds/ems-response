"""Text, JSON and CSV outputs."""

from __future__ import annotations

import csv
import io
import json

from ems_response import __version__
from ems_response.analysis import CLASSES, INTERVALS, LABELS, Analysis
from ems_response.policy import TARGETED
from ems_response.rules import RULES

NOTE = ("All data is synthetic: Synthetic County (fictional). Targets are local policy "
        "examples; interval definitions are modeled on common NFPA 1710 / 1221-style intervals, "
        "and nothing here claims compliance with any standard.")


def issues_csv(an: Analysis) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["line", "incident", "rule", "severity", "field", "text"])
    for i in an.dataset.issues:
        w.writerow([i.line, i.incident, i.rule, i.severity, i.field, i.text])
    return buf.getvalue()


def rule_counts(an: Analysis) -> dict[str, int]:
    counts = dict.fromkeys(RULES, 0)
    for i in an.dataset.issues:
        counts[i.rule] += 1
    return counts


def to_json(an: Analysis) -> str:
    counts = rule_counts(an)
    p = an.policy
    data = {
        "tool": "ems-response", "version": __version__, "note": NOTE, "policy": p.name,
        "percentile": p.percentile, "min_n": p.min_n,
        "emergency_priorities": list(p.emergency_priorities), "totals": an.totals,
        "rules": {r: {"severity": RULES[r].severity, "title": RULES[r].title,
                      "count": counts[r]} for r in RULES},
        "headline": an.headline, "breakdowns": an.breakdowns, "utilization": an.utilization,
        "mutual_aid": an.mutual_aid, "cancellations": an.cancellations, "story": an.story,
        "trend": an.trend, "zone_month": an.zone_month,
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _table(headers: list[str], rows: list[list[object]]) -> list[str]:
    cells = [[str(c) for c in r] for r in rows]
    widths = [max(len(h), *(len(r[i]) for r in cells)) if cells else len(h)
              for i, h in enumerate(headers)]
    out = ["  ".join(h.ljust(w) for h, w in zip(headers, widths, strict=True)).rstrip()]
    for r in cells:
        out.append("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip())
    return out


def num(v: float | None) -> str:
    """A rounded number for display: a dash when suppressed, never a negative zero."""
    if v is None:
        return "-"
    return f"{0.0 if v == 0 else v:g}"


def to_text(an: Analysis) -> str:
    t, p = an.totals, an.policy
    pl = p.plabel
    out = [f"ems-response {__version__}", NOTE, "",
           f"Policy: {p.name}; {pl} by linear interpolation (R type 7), suppressed under "
           f"n {p.min_n}",
           f"Rows {t['rows']}, usable {t['usable_rows']}, error rows {t['error_rows']}, "
           f"findings {t['issues']} ({t['errors']} error, {t['warnings']} warning)",
           f"Incidents {t['incidents']}, analyzed {t['analyzed']} ({t['emergency']} emergency, "
           f"{t['non_emergency']} non-emergency), left out for errors {t['error_incidents']}, "
           f"mutual aid given {t['given_incidents']}, no unit arrived "
           f"{t['no_arrival_incidents']}", ""]
    if an.story:
        out += ["Story: " + an.story["text"], ""]
    for c in CLASSES:
        h = an.headline[c]
        out.append(f"{c.capitalize()} ({h['n']} incidents), minutes (n / median / {pl} / "
                   "within target)")
        rows = [[LABELS[iv], h[iv]["n"], num(h[iv]["median"]), num(h[iv]["p"]),
                 f"{h[iv]['pct']}%" if iv in TARGETED else "-"] for iv in INTERVALS]
        out += _table(["interval", "n", "median", pl, "within"], rows) + [""]
    for dim in ("priority", "zone", "density", "month"):
        out.append(f"Total response by {dim}")
        rows = [[b["key"], b["class"], b["n"], num(b["total_response"]["median"]),
                 num(b["total_response"]["p"]), f"{b['total_response']['pct']}%"]
                for b in an.breakdowns[dim]]
        out += _table([dim, "class", "n", "median", pl, "within"], rows) + [""]
    out.append(f"Unit hour utilization (flag above {p.uhu_flag:g})")
    out += _table(["unit", "type", "responses", "duty h", "busy h", "uhu", "flagged hours"],
                  [[u["unit"], u["type"], u["responses"], num(u["duty_hours"]),
                    num(u["busy_hours"]), f"{u['uhu']:.3f}",
                    " ".join(u["flagged_hours"]) or "-"] for u in an.utilization]) + [""]
    out.append("Mutual aid by zone (incidents in zone, received, given)")
    out += _table(["zone", "incidents", "received", "given", "net"],
                  [[m["zone"], m["incidents"], m["received"], m["given"], m["net"]]
                   for m in an.mutual_aid]) + [""]
    c = an.cancellations
    out.append(f"Cancelled responses {c['responses']} ({c['before_arrival']} before arrival), "
               f"{num(c['busy_hours'])} committed hours; incidents with no arrival "
               f"{c['no_arrival_incidents']}; re-dispatched incidents "
               f"{c['redispatched_incidents']}")
    out += ["", "Findings by rule"]
    counts = rule_counts(an)
    out += _table(["rule", "severity", "count", "title"],
                  [[r, RULES[r].severity, counts[r], RULES[r].title] for r in RULES])
    return "\n".join(out) + "\n"
