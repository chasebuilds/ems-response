"""Self-contained HTML report: inline SVG charts, tabs, light and dark, no external assets.

Tabs are chosen with a ?tab= query (and ?theme=light or dark), never a #hash, so a link or a
headless screenshot can open any tab directly.
"""

from __future__ import annotations

from html import escape
from typing import Any

from ems_response import __version__
from ems_response._style import CSS as BASE_CSS
from ems_response.analysis import CLASSES, DIMENSIONS, INTERVALS, LABELS, Analysis
from ems_response.policy import TARGETED
from ems_response.reports import NOTE, num, rule_counts
from ems_response.rules import RULES

TABS = (("overview", "Overview"), ("intervals", "Intervals"), ("targets", "Targets"),
        ("zones", "Zones"), ("units", "Units"), ("trend", "Trend"), ("issues", "Issues"))
PARTS = ("call_answer", "call_processing", "turnout", "travel")
PART_CLASS = {"call_answer": "f4", "call_processing": "f1", "turnout": "f3", "travel": "f0"}
CLASS_NAME = {"emergency": "Emergency", "non-emergency": "Non-emergency"}

EXTRA_CSS = """
.vline{stroke:var(--muted);stroke-width:1.2;stroke-dasharray:2 3}
.ln.dash{stroke-dasharray:6 4}
.mk{fill:var(--accent)}.mk.alt{fill:var(--blue)}
.vtabs{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
.vtabs button{border:1px solid var(--edge);background:var(--pill);color:var(--ink);
border-radius:999px;padding:4px 12px;font:inherit;font-size:12px;cursor:pointer}
.vtabs button.on{background:var(--pill-on);color:var(--pill-on-ink)}
.callout{border-left:4px solid var(--accent);padding:8px 14px;margin:0 0 14px;font-size:14px}
.chart{overflow-x:auto}.chart svg{display:block;min-width:640px}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,640px),1fr));gap:16px}
.two>div{min-width:0}
.two h3,.chartbox h3{font-size:14px;margin:0 0 8px}
td.h1{background:rgba(224,138,44,.14)}td.h2{background:rgba(224,138,44,.28)}
td.h3{background:rgba(194,85,31,.42)}
td.hot{font-weight:700;outline:2px solid var(--bad);outline-offset:-2px}
td.off{color:var(--muted)}
"""

JS = """
(function(){
var p=new URLSearchParams(location.search),t=p.get('theme');
if(t==='dark'||t==='light'){document.documentElement.setAttribute('data-theme',t);}
var tabs=%TABS%;
function show(id){if(tabs.indexOf(id)<0)id='overview';
tabs.forEach(function(x){var s=document.getElementById(x);if(s)s.hidden=(x!==id);
var a=document.querySelector('nav a[data-tab="'+x+'"]');if(a)a.classList.toggle('on',x===id);});}
document.querySelectorAll('nav a[data-tab]').forEach(function(a){
a.addEventListener('click',function(ev){ev.preventDefault();var id=a.getAttribute('data-tab');
var q=new URLSearchParams(location.search);q.set('tab',id);
history.replaceState(null,'','?'+q.toString());show(id);window.scrollTo(0,0);});});
show(p.get('tab')||'overview');window.scrollTo(0,0);
setTimeout(function(){window.scrollTo(0,0);},0);
document.getElementById('theme').addEventListener('click',function(){
var r=document.documentElement,d=r.getAttribute('data-theme');
var dark=d?d==='dark':matchMedia('(prefers-color-scheme: dark)').matches;
r.setAttribute('data-theme',dark?'light':'dark');});
function group(sel,attr,panel){document.querySelectorAll(sel+' button').forEach(function(b){
b.addEventListener('click',function(){var k=b.getAttribute(attr);
document.querySelectorAll(sel+' button').forEach(function(x){x.classList.toggle('on',x===b);});
document.querySelectorAll(panel).forEach(function(pn){pn.hidden=pn.getAttribute(attr)!==k;});});});}
group('#dfilter','data-d','.dpanel');group('#tfilter','data-t','.tpanel');
document.querySelectorAll('#rfilter button').forEach(function(b){
b.addEventListener('click',function(){var r=b.getAttribute('data-k');
document.querySelectorAll('#rfilter button').forEach(function(x){x.classList.toggle('on',x===b);});
document.querySelectorAll('#issuetable tbody tr').forEach(function(tr){
tr.hidden=!(r==='all'||tr.getAttribute('data-rule')===r);});});});
})();
""".replace("%TABS%", "[" + ",".join(f"'{k}'" for k, _ in TABS) + "]")


def _e(v: object) -> str:
    return escape(str(v), quote=True)


def _tile(k: str, v: str, hi: bool = False) -> str:
    return (f'<div class="tile{" hi" if hi else ""}"><div class="k">{_e(k)}</div>'
            f'<div class="v">{_e(v)}</div></div>')


def _table(headers: list[str], rows: list[list[Any]], left: int = 1,
           ids: list[str] | None = None, table_id: str = "") -> str:
    head = "".join(f'<th scope="col" class="{"" if i < left else "n"}">{_e(h)}</th>'
                   for i, h in enumerate(headers))
    body = []
    for k, r in enumerate(rows):
        cells = "".join(f'<td class="{"" if i < left else "n"}">{_e(c)}</td>'
                        for i, c in enumerate(r))
        attr = f' data-rule="{_e(ids[k])}"' if ids else ""
        body.append(f"<tr{attr}>{cells}</tr>")
    tid = f' id="{table_id}"' if table_id else ""
    return (f'<div class="scroll"><table{tid}><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def _svg(w: int, h: int, aria: str, body: str) -> str:
    return (f'<div class="chart"><svg viewBox="0 0 {w} {h}" width="100%" role="img" '
            f'aria-label="{_e(aria)}" xmlns="http://www.w3.org/2000/svg">{body}</svg></div>')


def hbar(items: list[tuple[str, float, int, str]], aria: str, left: int = 120,
         top: float | None = None, mark: float | None = None) -> str:
    """Horizontal bars from zero. Each item is (label, value, colour index, value text).

    The value text is printed beside every bar, so colour is never the only signal; mark draws a
    dashed threshold line.
    """
    if not items or max(v for _, v, _, _ in items) == 0:
        return '<p class="note">Nothing to show.</p>'
    w, right, row = 640, 150, 24
    top = top or max(max(v for _, v, _, _ in items), mark or 0)
    p = []
    for i, (label, v, c, text) in enumerate(items):
        y = 4 + row * i
        bw = (w - left - right) * v / top
        p.append(f'<text class="muted" x="{left - 8}" y="{y + 15}" text-anchor="end">'
                 f'{_e(label)}</text><rect class="bar b{c}" x="{left}" y="{y + 3}" '
                 f'width="{max(bw, 1.5):.1f}" height="{row - 8}" rx="4"><title>{_e(label)}: '
                 f'{_e(text)}</title></rect><text x="{left + bw + 6:.1f}" y="{y + 15}">'
                 f'{_e(text)}</text>')
    if mark:
        x = left + (w - left - right) * mark / top
        p.append(f'<line class="tgt" x1="{x:.1f}" x2="{x:.1f}" y1="0" '
                 f'y2="{4 + row * len(items)}"><title>threshold {num(mark)}</title></line>')
    return _svg(w, 8 + row * len(items), aria, "".join(p))


def stack(items: list[tuple[str, list[float | None], str]], aria: str) -> str:
    """Stacked horizontal bars of interval medians, with a note printed at the end."""
    items = [x for x in items if all(v is not None for v in x[1])]
    if not items:
        return '<p class="note">Nothing to show.</p>'
    w, left, right, row = 640, 100, 90, 26
    top = max(sum(v or 0 for v in vals) for _, vals, _ in items) * 1.08 or 1
    scale = (w - left - right) / top
    p = []
    for i, (label, vals, note) in enumerate(items):
        y = 4 + row * i
        x = float(left)
        p.append(f'<text class="muted" x="{left - 8}" y="{y + 16}" text-anchor="end">'
                 f'{_e(label)}</text>')
        for part, v in zip(PARTS, vals, strict=True):
            bw = (v or 0) * scale
            p.append(f'<rect class="{PART_CLASS[part]}" x="{x:.1f}" y="{y + 3}" '
                     f'width="{max(bw, 0.5):.1f}" height="{row - 8}"><title>{_e(label)} '
                     f'{_e(LABELS[part])}: {num(v)} min</title></rect>')
            x += bw
        p.append(f'<text x="{x + 6:.1f}" y="{y + 16}">{_e(note)}</text>')
    return _svg(w, 8 + row * len(items), aria, "".join(p))


def legend(parts: tuple[str, ...]) -> str:
    return '<div class="legend">' + "".join(
        f'<span><span class="sw {PART_CLASS[p]}"></span>{_e(LABELS[p])}</span>'
        for p in parts) + "</div>"


def columns(values: list[tuple[str, float | None, int]], aria: str, min_n: int) -> str:
    """Vertical bars by hour of day; a suppressed hour prints a dash instead of a bar."""
    if not any(v for _, v, _ in values):
        return '<p class="note">Nothing to show.</p>'
    w, h, left, bottom, top_pad = 640, 200, 36, 24, 12
    peak = max(v or 0 for _, v, _ in values) * 1.1 or 1
    plot = h - bottom - top_pad
    step = (w - left - 8) / len(values)
    p = [f'<line class="axis" x1="{left}" x2="{w - 8}" y1="{top_pad + plot}" '
         f'y2="{top_pad + plot}"/>']
    for i, (label, v, n) in enumerate(values):
        x = left + i * step
        if v is None:
            p.append(f'<text class="muted" x="{x + step / 2:.1f}" y="{top_pad + plot - 4}" '
                     f'text-anchor="middle">-<title>{_e(label)}:00 n {n}, under {min_n}: '
                     "suppressed</title></text>")
        else:
            bh = plot * v / peak
            p.append(f'<rect class="bar b1" x="{x + 2:.1f}" y="{top_pad + plot - bh:.1f}" '
                     f'width="{max(step - 4, 1):.1f}" height="{bh:.1f}" rx="2"><title>'
                     f'{_e(label)}:00 {num(v)} min, n {n}</title></rect>')
        if i % 3 == 0:
            p.append(f'<text class="muted" x="{x + step / 2:.1f}" y="{h - 8}" '
                     f'text-anchor="middle">{_e(label)}</text>')
    for frac in (0.5, 1.0):
        v = peak * frac / 1.1
        y = top_pad + plot - plot * v / peak
        p.append(f'<text class="muted" x="{left - 4}" y="{y + 4:.1f}" text-anchor="end">'
                 f'{v:.0f}</text>')
    return _svg(w, h, aria, "".join(p))


def line_chart(bins: list[dict], zone: str, marker: str | None, aria: str, pl: str) -> str:
    """Two series over time bins: one zone (solid line, circles) and every other zone (dashed
    line, squares). A suppressed bin leaves a gap and prints its n. marker is an ISO date."""
    pts = [(b["start"], b["zone"], b["others"]) for b in bins]
    vals = [s["p"] for _, a, o in pts for s in (a, o) if s["p"] is not None]
    if len(pts) < 2 or not vals:
        return '<p class="note">Not enough data to chart.</p>'
    w, h, left, bottom, top_pad, right = 700, 260, 40, 28, 14, 110
    peak = max(vals) * 1.15
    plot = h - bottom - top_pad
    step = (w - left - right) / (len(pts) - 1)

    def xy(i: float, v: float) -> tuple[float, float]:
        return left + i * step, top_pad + plot * (1 - v / peak)

    p = []
    for tick in range(0, int(peak) + 1, 5):
        y = xy(0, tick)[1]
        p.append(f'<line class="axis" x1="{left}" x2="{w - right}" y1="{y:.1f}" y2="{y:.1f}"/>'
                 f'<text class="muted" x="{left - 6}" y="{y + 4:.1f}" text-anchor="end">'
                 f'{tick}</text>')
    if marker:
        k = sum(s <= marker for s, _, _ in pts) - 1
        if k >= 0:
            x = xy(k, 0)[0]
            p.append(f'<line class="vline" x1="{x:.1f}" x2="{x:.1f}" y1="{top_pad}" '
                     f'y2="{top_pad + plot}"><title>unit move {_e(marker)}</title></line>'
                     f'<text class="muted" x="{x + 4:.1f}" y="{top_pad + 10}">unit move '
                     f'{_e(marker[5:])}</text>')
    for idx, cls, name in ((1, "ln l0", f"zone {zone}"), (2, "ln l1 dash", "other zones")):
        segs: list[list[tuple[int, dict]]] = []
        cur: list[tuple[int, dict]] = []
        for i, pt in enumerate(pts):
            s = pt[idx]
            if s["p"] is None:
                if cur:
                    segs.append(cur)
                cur = []
                x = xy(i, 0)[0]
                p.append(f'<text class="muted" x="{x:.1f}" y="{top_pad + plot - 6}" '
                         f'text-anchor="middle">n {s["n"]}</text>')
            else:
                cur.append((i, s))
        if cur:
            segs.append(cur)
        last = None
        for seg in segs:
            d = " ".join(f'{"M" if j == 0 else "L"}{xy(i, s["p"])[0]:.1f},'
                         f'{xy(i, s["p"])[1]:.1f}' for j, (i, s) in enumerate(seg))
            p.append(f'<path class="{cls}" d="{d}"/>')
            for i, s in seg:
                x, y = xy(i, s["p"])
                last = (x, y)
                tip = (f'<title>{_e(name)} from {_e(pts[i][0])}: {pl} {num(s["p"])} min, '
                       f'n {s["n"]}</title>')
                if idx == 1:
                    p.append(f'<circle class="mk" cx="{x:.1f}" cy="{y:.1f}" r="4">{tip}</circle>')
                else:
                    p.append(f'<rect class="mk alt" x="{x - 3.5:.1f}" y="{y - 3.5:.1f}" '
                             f'width="7" height="7">{tip}</rect>')
        if last:
            p.append(f'<text x="{last[0] + 8:.1f}" y="{last[1] + 4:.1f}">{_e(name)}</text>')
    for i, (start, _, _) in enumerate(pts):
        p.append(f'<text class="muted" x="{xy(i, 0)[0]:.1f}" y="{h - 8}" text-anchor="middle">'
                 f'{_e(start[5:])}</text>')
    return _svg(w, h, aria, "".join(p))


def _mp(cell: dict) -> str:
    """median / percentile for a table cell."""
    return f"{num(cell['median'])} / {num(cell['p'])}"


def _band(pct: float) -> int:
    return 2 if pct >= 90 else 3 if pct >= 80 else 4


def _within_bars(rows: list[dict], cls: str) -> list[tuple[str, float, int, str]]:
    key = "total_response"
    return [(r["key"], r[key]["pct"], _band(r[key]["pct"]),
             f'{r[key]["pct"]}% of {r[key]["target_n"]}') for r in rows
            if r["class"] == cls and r[key]["target_n"]]


def _heat(an: Analysis) -> str:
    """Unit by hour of day utilization. Every cell prints its value; a flagged cell is bold,
    outlined and starred, so the shading is never the only signal."""
    flag = an.policy.uhu_flag
    head = "".join(f'<th scope="col" class="n">{h:02d}</th>' for h in range(24))
    body = []
    for u in an.utilization:
        cells = []
        for x in u["hours"]:
            v = x["uhu"]
            if v is None:
                cells.append('<td class="n off">off</td>')
                continue
            band = 0 if v < 0.15 else 1 if v < 0.3 else 2 if v <= flag else 3
            hot = " hot" if x["flag"] else ""
            cells.append(f'<td class="n h{band}{hot}">{v:.2f}{"*" if x["flag"] else ""}</td>')
        body.append(f'<tr><td>{_e(u["unit"])}</td>{"".join(cells)}</tr>')
    return (f'<div class="scroll"><table><thead><tr><th scope="col">Unit</th>{head}</tr>'
            f'</thead><tbody>{"".join(body)}</tbody></table></div>')


def _class_tiles(an: Analysis, cls: str) -> str:
    h, pl = an.headline[cls], an.policy.plabel
    tr = h["total_response"]
    return "".join([
        _tile("Incidents", f"{h['n']:,}"),
        _tile(f"Total response {pl}", f"{num(tr['p'])} min", True),
        _tile("Total response within target", f"{tr['pct']}%", True),
        _tile(f"Travel {pl}", f"{num(h['travel']['p'])} min"),
        _tile(f"Turnout {pl}", f"{num(h['turnout']['p'])} min"),
        _tile(f"Call processing {pl}", f"{num(h['call_processing']['p'])} min")])


def _prio(an: Analysis, cls: str) -> str:
    ps = [p for p in an.policy.priorities if an.policy.emergency(p) == (cls == "emergency")]
    return " and ".join(str(p) for p in ps)


def _two(charts: list[tuple[str, str]]) -> str:
    return '<div class="two">' + "".join(f"<div><h3>{_e(t)}</h3>{c}</div>"
                                         for t, c in charts) + "</div>"


def to_html(an: Analysis) -> str:
    t, pol = an.totals, an.policy
    pl = pol.plabel
    flag = pol.uhu_flag
    tiles = "".join([
        _tile("Rows in file", f"{t['rows']:,}"), _tile("Incidents", f"{t['incidents']:,}"),
        _tile("Analyzed incidents", f"{t['analyzed']:,}", True),
        _tile("Findings", str(t["issues"]), True),
        _tile("Rows with an error", str(t["error_rows"])),
        _tile("Cancelled responses", str(t["cancelled_rows"])),
        _tile("Mutual aid given", str(t["given_incidents"])),
        _tile("Unit-hours flagged", str(sum(len(u["flagged_hours"]) for u in an.utilization)))])
    split = (
        f'<p class="note">{t["rows"]:,} rows (one per unit response) describe '
        f'{t["incidents"]:,} incidents. {t["error_rows"]} rows have an error and leave the '
        f'analysis; their {t["error_incidents"]} incidents leave the response statistics too, '
        f'taking {t["clean_rows_left_out"]} otherwise clean rows with them. '
        f'{t["warning_only_rows"]} rows carry only a warning and stay. Of the rest, '
        f'{t["given_incidents"]} incidents are mutual aid given outside the county and '
        f'{t["no_arrival_incidents"]} had every unit cancelled before arrival: both count in '
        f'unit workload but not in response times. That leaves {t["analyzed"]:,} incidents, '
        f'{t["emergency"]:,} emergency and {t["non_emergency"]:,} non-emergency, each measured '
        "once from its first unit on scene. A row can be cancelled and flagged at once.</p>")
    story = (f'<p class="callout"><b>Story found.</b> {_e(an.story["text"])}</p>'
             if an.story else '<p class="note">No sustained rise found by the story finder.</p>')
    class_panels = "".join(
        f'<div class="panel"><h2>{CLASS_NAME[c]} (priority {_prio(an, c)})</h2>'
        f'<div class="tiles">{_class_tiles(an, c)}</div></div>' for c in CLASSES)
    dens_charts = _two([(CLASS_NAME[c], hbar(
        _within_bars(an.breakdowns["density"], c),
        f"{c} percent within total response target by density", 90, 100)) for c in CLASSES])
    stack_items = [(f'Priority {b["key"]}', [b[k]["median"] for k in PARTS],
                    f'{num(b["total_response"]["median"])} total')
                   for b in an.breakdowns["priority"]]
    # The segments differ only by colour, so the same medians are printed as a table too.
    stack_table = _table(["Priority", "Class", *(f"{LABELS[k]} median" for k in PARTS),
                          "Total response median"],
                         [[b["key"], b["class"], *(num(b[k]["median"]) for k in PARTS),
                           num(b["total_response"]["median"])]
                          for b in an.breakdowns["priority"]], 2)
    hour_charts = "".join(
        f'<div class="chartbox"><h3>{CLASS_NAME[c]} total response {pl} by hour received</h3>'
        + columns([(b["key"], b["total_response"]["p"], b["n"]) for b in an.breakdowns["hour"]
                   if b["class"] == c], f"{c} total response {pl} by hour", pol.min_n)
        + "</div>" for c in CLASSES)
    dbuttons = "".join(f'<button class="{"on" if i == 0 else ""}" data-d="{d}">{d}</button>'
                       for i, d in enumerate(DIMENSIONS))
    iv_heads = [f"{LABELS[i]} median / {pl}" for i in INTERVALS]
    dpanels = "".join(
        f'<div class="dpanel" data-d="{d}"{"" if i == 0 else " hidden"}>'
        + _table([d, "class", "n", *iv_heads],
                 [[b["key"], b["class"], b["n"], *(_mp(b[iv]) for iv in INTERVALS)]
                  for b in an.breakdowns[d]], 2) + "</div>" for i, d in enumerate(DIMENSIONS))
    head_rows = [[LABELS[iv], CLASS_NAME[c], an.headline[c][iv]["target_n"],
                  an.headline[c][iv]["within"], f'{an.headline[c][iv]["pct"]}%',
                  num(an.headline[c][iv]["p"])] for iv in TARGETED for c in CLASSES]
    tbuttons = "".join(f'<button class="{"on" if i == 0 else ""}" data-t="{d}">{d}</button>'
                       for i, d in enumerate(DIMENSIONS))
    tpanels = "".join(
        f'<div class="tpanel" data-t="{d}"{"" if i == 0 else " hidden"}>'
        + _table([d, "class", "n", *(f"{LABELS[iv]} within" for iv in TARGETED)],
                 [[b["key"], b["class"], b["n"],
                   *(f'{b[iv]["pct"]}% of {b[iv]["target_n"]}' for iv in TARGETED)]
                  for b in an.breakdowns[d]], 2) + "</div>" for i, d in enumerate(DIMENSIONS))
    zone_within = _two([(CLASS_NAME[c], hbar(
        _within_bars(an.breakdowns["zone"], c),
        f"{c} percent within total response target by zone", 60, 100)) for c in CLASSES])
    zone_travel = _two([(CLASS_NAME[c], hbar(
        [(b["key"], b["travel"]["p"] or 0, 0 if c == "emergency" else 1,
          f'{num(b["travel"]["p"])} min, n {b["travel"]["n"]}')
         for b in an.breakdowns["zone"] if b["class"] == c],
        f"{c} travel {pl} by zone", 60)) for c in CLASSES])
    ma_rows = [[m["zone"], m["name"], m["incidents"], m["received"], f'{m["received_pct"]}%',
                m["given"], f'{m["net"]:+d}' if m["net"] else "0"] for m in an.mutual_aid]
    months = [c["month"] for c in an.zone_month[0]["months"]] if an.zone_month else []
    zm_rows = [[z["zone"], *(f'{num(c["p"])} (n {c["n"]})' for c in z["months"])]
               for z in an.zone_month]
    uhu_items = [(u["unit"], u["uhu"], 4 if u["flag"] else 1,
                  f'{u["uhu"]:.3f}{" over" if u["flag"] else ""}') for u in an.utilization]
    unit_rows = [[u["unit"], u["type"], ", ".join(u["stations"]), u["responses"],
                  u["cancelled"], num(u["duty_hours"]), num(u["busy_hours"]), f'{u["uhu"]:.3f}',
                  num(u["off_duty_hours"]), len(u["flagged_hours"])] for u in an.utilization]
    cn = an.cancellations
    c_tiles = "".join([
        _tile("Cancelled responses", str(cn["responses"])),
        _tile("Before arrival", str(cn["before_arrival"])),
        _tile("Committed hours", num(cn["busy_hours"])),
        _tile("Incidents with no arrival", str(cn["no_arrival_incidents"])),
        _tile("Re-dispatched incidents", str(cn["redispatched_incidents"]))])
    reason_rows = [[r["reason"], r["n"]] for r in cn["reasons"]]
    tr, s = an.trend, an.story
    zone = tr["zone"] or "-"
    move = s["move"]["date"] if s and s.get("move") else None
    trend_chart = (line_chart(tr["bins"], zone, move, f"Priority {pol.story_priority} travel "
                              f"{pl} in zone {zone} against every other zone", pl)
                   if tr["zone"] else '<p class="note">No story zone to follow.</p>')
    tr_rows = [[b["start"], b["zone"]["n"], num(b["zone"]["median"]), num(b["zone"]["p"]),
                b["others"]["n"], num(b["others"]["median"]), num(b["others"]["p"])]
               for b in tr["bins"]]
    counts = rule_counts(an)
    rule_rows = [[r.id, r.severity, r.title, counts[r.id]] for r in RULES.values()]
    filt = '<button class="on" data-k="all">all</button>' + "".join(
        f'<button data-k="{r}">{r}</button>' for r in RULES if counts[r])
    issue_rows = [[i.line, i.incident or "-", i.rule, i.severity, i.field, i.text]
                  for i in an.dataset.issues]
    nav = "".join(f'<a href="?tab={k}" data-tab="{k}">{v}</a>' for k, v in TABS)
    head = ('<header><div><h1>ems-response report</h1><div class="sub">Synthetic County '
            f'(fictional), {_e(pol.name)}, ems-response {__version__}</div></div><nav>{nav}'
            '<button id="theme" type="button">Theme</button></nav></header>')
    sup = (f"The {pl} uses linear interpolation between ranks (R type 7) and shows as a dash "
           f"when a group has fewer than {pol.min_n} values. n is always shown.")
    sections = f"""
<section id="overview"><div class="panel"><h2>Overview</h2>{split}<div class="tiles">{tiles}</div>
</div>
<div class="panel"><h2>Story</h2>{story}</div>
{class_panels}
<div class="panel"><h2>Within the total response target, by density</h2><p class="note">
Emergency and non-emergency calls are never pooled. Targets are local policy examples, not a
standard.</p>{dens_charts}</div>
</section>
<section id="intervals" hidden><div class="panel"><h2>Interval medians by priority</h2>
<p class="note">Minutes from call received to the first unit on scene, split into its parts.</p>
{stack(stack_items, "Median call answer, processing, turnout and travel by priority")}
{legend(PARTS)}{stack_table}</div>
<div class="panel"><h2>Every interval</h2><p class="note">Minutes, median / {_e(pl)}.
{_e(sup)} Hour and month come from the call received time.</p>
<div class="vtabs" id="dfilter">{dbuttons}</div>{dpanels}</div>
<div class="panel"><h2>By hour of day</h2>{hour_charts}</div></section>
<section id="targets" hidden><div class="panel"><h2>Percent within target</h2>
<p class="note">A call is within target when the interval is at or under the local policy
target for its priority and density. Targets are examples, not a standard.</p>
{_table(["Interval", "Class", "n", "Within", "Pct", pl], head_rows, 2)}</div>
<div class="panel"><h2>By group</h2><div class="vtabs" id="tfilter">{tbuttons}</div>
{tpanels}</div>
<div class="panel"><h2>Total response within target by zone</h2>{zone_within}</div></section>
<section id="zones" hidden><div class="panel"><h2>Travel {_e(pl)} by zone</h2>{zone_travel}</div>
<div class="panel"><h2>Mutual aid by zone</h2><p class="note">Received: incidents in the zone
answered by an outside unit (they stay in the zone's response times). Given: incidents outside
the county answered by a unit based in the zone (they count in workload only).</p>
{_table(["Zone", "Name", "Incidents", "Received", "Received pct", "Given", "Net given"],
        ma_rows, 2)}</div>
<div class="panel"><h2>Priority {pol.story_priority} travel {_e(pl)} by zone and month</h2>
<p class="note">Minutes, with n. {_e(sup)}</p>
{_table(["Zone", *months], zm_rows, 1)}</div></section>
<section id="units" hidden><div class="panel"><h2>Unit hour utilization</h2>
<p class="note">Committed time (dispatch to clear, cancelled responses included) over on-duty
time. The dashed line is the example policy flag at {num(flag)}; a flagged unit says "over".</p>
{hbar(uhu_items, "Unit hour utilization by unit", 60, None, flag)}
{_table(["Unit", "Type", "Stations", "Responses", "Cancelled", "On duty h", "Committed h",
         "UHU", "Committed off duty h", "Hours flagged"], unit_rows, 3)}</div>
<div class="panel"><h2>By hour of day</h2><p class="note">Share of each on-duty clock hour spent
committed, over the whole period. A star and an outline mark a value above {num(flag)}; "off"
means the unit is never on duty in that hour.</p>{_heat(an)}</div>
<div class="panel"><h2>Cancelled responses</h2><p class="note">A cancelled response never defines
a response time, but its committed time counts in unit workload above.</p>
<div class="tiles">{c_tiles}</div>{_table(["Reason", "Responses"], reason_rows, 1)}</div>
</section>
<section id="trend" hidden><div class="panel"><h2>Priority {pol.story_priority} travel, zone
{_e(zone)} against every other zone</h2><p class="note">{_e(pl)} minutes per {tr["bin_days"]}-day
bin. Solid line with circles: zone {_e(zone)}. Dashed line with squares: all other zones. The
dotted line marks the unit move named in the story. {_e(sup)}</p>{trend_chart}</div>
<div class="panel"><h2>Bins</h2>
{_table(["Bin start", f"Zone {zone} n", "Median", pl, "Others n", "Median", pl], tr_rows, 1)}
</div></section>
<section id="issues" hidden><div class="panel"><h2>Rules</h2>
{_table(["Rule", "Severity", "Title", "Count"], rule_rows, 3)}</div>
<div class="panel"><h2>Every finding</h2><div class="filters" id="rfilter">{filt}</div>
{_table(["Line", "Incident", "Rule", "Severity", "Field", "Text"], issue_rows, 6,
        [i.rule for i in an.dataset.issues], "issuetable")}</div></section>"""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>ems-response report</title><style>{BASE_CSS}{EXTRA_CSS}</style></head><body>"
            f'<div class="wrap">{head}{sections}<footer>{_e(NOTE)}</footer></div>'
            f"<script>{JS}</script></body></html>\n")
