import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from helpers import mk, run

from ems_response.html_report import TABS, columns, hbar, line_chart, stack, to_html
from ems_response.rules import RULES

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "docs" / "example-report.html").read_text(encoding="utf-8")
TAB_IDS = [k for k, _ in TABS]
NEG_ZERO = re.compile(r"(?<![\w.])-0(?:\.0+)?(?![\d.])")


class Collect(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.ids, self.errors = [], [], []
        self.void = {"meta", "br", "hr", "img", "input", "link", "path", "line", "rect",
                     "circle"}

    def handle_starttag(self, tag, attrs):
        self.ids += [v for k, v in attrs if k == "id"]
        if tag not in self.void:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.ids += [v for k, v in attrs if k == "id"]

    def handle_endtag(self, tag):
        if tag in self.void:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(tag)
        else:
            self.stack.pop()


def parsed(doc=HTML):
    p = Collect()
    p.feed(doc)
    return p


def small():
    from datetime import timedelta

    from helpers import T0

    rows = [mk(inc=f"E{i}", received=T0 + timedelta(hours=i)) for i in range(3)]
    rows.append(mk(inc="N1", priority="3"))
    rows.append(mk(inc="C1", cancelled="Y"))
    return to_html(run(rows))


def test_tags_balance():
    p = parsed()
    assert not p.errors and not p.stack


def test_small_report_tags_balance():
    p = parsed(small())
    assert not p.errors and not p.stack


def test_ids_are_unique():
    ids = parsed().ids
    assert len(ids) == len(set(ids))


def test_seven_tabs():
    assert TAB_IDS == ["overview", "intervals", "targets", "zones", "units", "trend", "issues"]


@pytest.mark.parametrize("tab", TAB_IDS)
def test_tab_section_and_query_link(tab):
    assert f'<section id="{tab}"' in HTML and f'href="?tab={tab}"' in HTML


def test_tabs_use_query_not_hash():
    assert 'href="#' not in HTML and "location.hash" not in HTML and "hashchange" not in HTML
    assert "p.get('tab')" in HTML and "history.replaceState" in HTML


def test_theme_query_supported():
    assert "p.get('theme')" in HTML


def test_only_overview_visible_at_first():
    assert HTML.count("<section ") == 7 and '<section id="overview">' in HTML
    assert HTML.count("<section id=") == 7 and len(re.findall(r'<section id="\w+" hidden>',
                                                               HTML)) == 6


def test_no_external_assets():
    assert not re.findall(r'(?:src|href)="https?://', HTML)
    assert "<link" not in HTML and "@import" not in HTML and "url(http" not in HTML


def test_one_inline_script():
    assert HTML.count("<script") == 1 and "<script src" not in HTML


def test_inline_svg_charts_present():
    assert HTML.count("<svg") >= 10 and 'role="img"' in HTML


@pytest.mark.parametrize("doc", ["demo", "small"])
def test_every_chart_in_its_own_scroller(doc):
    d = HTML if doc == "demo" else small()
    assert d.count("<svg") == d.count('<div class="chart"><svg')
    assert ".chart{overflow-x:auto}.chart svg{display:block;min-width:640px}" in d


@pytest.mark.parametrize("doc", ["demo", "small"])
def test_every_th_has_scope_col(doc):
    d = HTML if doc == "demo" else small()
    assert len(re.findall(r"<th[ >]", d)) == d.count('<th scope="col"') > 0


def test_no_empty_table_headers():
    assert not re.search(r"<th[^>]*></th>", HTML)


def test_light_and_dark_themes():
    assert "prefers-color-scheme:dark" in HTML and "data-theme=dark" in HTML
    assert 'id="theme"' in HTML and "backdrop-filter" in HTML


def test_viewport_and_title():
    assert 'name="viewport"' in HTML and "<title>ems-response report</title>" in HTML


def test_fictional_county_and_policy_notice():
    assert "Synthetic County (fictional)" in HTML and "local policy examples" in HTML
    assert "nothing here claims compliance" in HTML


def test_story_is_shown():
    assert "Story found" in HTML and "zone R2" in HTML and "unit M7" in HTML


def test_emergency_and_non_emergency_panels_are_separate():
    assert "<h2>Emergency (priority 1 and 2)</h2>" in HTML
    assert "<h2>Non-emergency (priority 3 and 4)</h2>" in HTML


def test_no_pooled_response_tile():
    tiles = HTML.split("<h2>Overview</h2>")[1].split("</div>\n</div>")[0]
    for word in ("p90", "Within target", "Travel", "Turnout"):
        assert word not in tiles, word


def test_within_target_tile_names_its_interval():
    # Five intervals have targets, so a bare "Within target" tile does not say which one.
    assert '<div class="k">Within target</div>' not in HTML
    assert HTML.count('<div class="k">Total response within target</div>') == 2


def test_stacked_interval_medians_also_printed_as_table():
    # The stacked segments differ only by colour; the same medians must be readable as text.
    sec = HTML.split('<section id="intervals"')[1].split("</section>")[0]
    first_panel = sec.split('<div class="panel"><h2>Every interval</h2>')[0]
    assert "<table" in first_panel and ">Travel median</th>" in first_panel


def test_overview_note_explains_overlaps():
    assert "leave the analysis" in HTML and "carry only a warning and stay" in HTML
    assert "can be cancelled and flagged at once" in HTML


@pytest.mark.parametrize("rid", list(RULES))
def test_every_rule_listed(rid):
    assert f">{rid}</td>" in HTML


def test_issue_rows_carry_rule_for_filtering():
    assert len(re.findall(r'<tr data-rule="ER\d{3}">', HTML)) == 31


@pytest.mark.parametrize("d", ["priority", "zone", "density", "hour", "month"])
def test_dimension_filters(d):
    assert f'data-d="{d}"' in HTML and f'data-t="{d}"' in HTML


def test_no_negative_zero():
    assert not NEG_ZERO.search(HTML)


def test_negative_zero_regex_works():
    assert NEG_ZERO.search(">-0<") and NEG_ZERO.search(" -0.0 ")
    assert not NEG_ZERO.search("2026-01-05") and not NEG_ZERO.search("-0.5")


def test_no_em_dash():
    assert chr(0x2014) not in HTML


def test_heat_flags_carry_a_star_not_only_colour():
    hot = re.findall(r'<td class="n h\d hot">([\d.]+\*)</td>', HTML)
    assert hot and all(v.endswith("*") for v in hot)
    assert len(hot) == HTML.count(" hot\">")


def test_bars_print_their_values():
    out = hbar([("a", 1, 1, "1 x"), ("b", 2, 2, "2 y")], "t")
    assert out.count("<rect") == 2 and ">1 x</text>" in out and ">2 y</text>" in out


def test_hbar_mark_line():
    assert 'class="tgt"' in hbar([("a", 0.2, 1, "0.2")], "t", mark=0.4)


def test_hbar_empty():
    assert "Nothing to show" in hbar([], "x") and "Nothing to show" in hbar([("a", 0, 1, "")],
                                                                           "x")


def test_stack_parts():
    s = stack([("P1", [0.1, 1.0, 1.0, 5.0], "7.1 total")], "t")
    assert s.count("<rect") == 4 and "7.1 total" in s


def test_stack_skips_suppressed():
    assert "Nothing to show" in stack([("P1", [None, 1.0, 1.0, 5.0], "x")], "t")


def test_columns_suppressed_hour_prints_dash():
    c = columns([("00", None, 3), ("01", 7.0, 40)], "t", 10)
    assert c.count("<rect") == 1 and "suppressed" in c and "n 40" in c


def test_line_chart_two_series_different_shapes():
    bins = [{"start": f"2026-01-{d:02d}", "zone": {"n": 20, "median": 9.0, "p": 15.0},
             "others": {"n": 90, "median": 6.0, "p": 11.0}} for d in (5, 19)]
    c = line_chart(bins, "R2", "2026-01-10", "t", "p90")
    assert c.count("<circle") == 2 and c.count("<rect") == 2 and "dash" in c
    assert "unit move" in c and "zone R2" in c and "other zones" in c


def test_line_chart_gap_for_suppressed_bin():
    bins = [{"start": f"2026-01-{d:02d}", "zone": {"n": n, "median": None if n < 10 else 9.0,
                                                   "p": None if n < 10 else 15.0},
             "others": {"n": 90, "median": 6.0, "p": 11.0}} for d, n in ((5, 20), (12, 4),
                                                                         (19, 20))]
    c = line_chart(bins, "R2", None, "t", "p90")
    assert ">n 4<" in c and c.count("<circle") == 2


def test_line_chart_not_enough():
    assert "Not enough" in line_chart([], "R2", None, "t", "p90")


def test_html_escapes_text():
    out = to_html(run([mk(inc="<b>x</b>", zone="Z9")]))
    assert "<b>x</b>" not in out and "&lt;b&gt;x&lt;/b&gt;" in out


def test_empty_input_renders():
    out = to_html(run([]))
    assert "No sustained rise" in out and "No story zone" in out


def test_report_is_deterministic():
    from ems_response import demo
    from ems_response.analysis import analyze
    from ems_response.loader import load_text
    from ems_response.policy import default_policy

    p = default_policy()
    d = load_text(demo.incidents_csv(), p, demo.units_csv(), demo.zones_csv())
    assert to_html(analyze(d, p)) == HTML


def test_screenshots_exist_and_are_png():
    for name in ("overview-light.png", "trend-dark.png"):
        data = (ROOT / "docs" / name).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 20_000
