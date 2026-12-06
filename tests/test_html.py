"""The HTML report: structure, tabs, accessibility, charts and the story."""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from helpers import run, series, txn

from fuel_audit.html_report import TABS, columns, hbar, mpg_chart, to_html
from fuel_audit.rules import DATA_RULES, REVIEW_RULES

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
    rows = series(8, mpg=11.0, every=1) + [txn(txn="X", vehicle="V2", grade="regular",
                                                when="2026-01-10T21:00:00-06:00")]
    return to_html(run(rows))


DOCS = {"demo": HTML, "small": small(), "empty": to_html(run([]))}


@pytest.mark.parametrize("doc", list(DOCS))
def test_tags_balance(doc):
    p = parsed(DOCS[doc])
    assert not p.errors and not p.stack


@pytest.mark.parametrize("doc", list(DOCS))
def test_ids_are_unique(doc):
    ids = parsed(DOCS[doc]).ids
    assert len(ids) == len(set(ids))


def test_six_tabs():
    assert TAB_IDS == ["overview", "queue", "mpg", "costs", "findings", "data"]


@pytest.mark.parametrize("tab", TAB_IDS)
def test_tab_section_and_query_link(tab):
    assert f'<section id="{tab}"' in HTML and f'href="?tab={tab}"' in HTML


def test_tabs_use_query_not_hash():
    assert 'href="#' not in HTML and "location.hash" not in HTML and "hashchange" not in HTML
    assert "p.get('tab')" in HTML and "history.replaceState" in HTML


def test_theme_query_supported():
    assert "p.get('theme')" in HTML and "data-theme" in HTML


def test_only_overview_visible_at_first():
    assert HTML.count("<section id=") == 6 and '<section id="overview">' in HTML
    assert len(re.findall(r'<section id="\w+" hidden>', HTML)) == 5


def test_no_external_assets():
    assert not re.findall(r'(?:src|href)="https?://', HTML)
    assert "<link" not in HTML and "@import" not in HTML and "url(http" not in HTML


def test_one_inline_script():
    assert HTML.count("<script") == 1 and "<script src" not in HTML


def test_inline_svg_charts_present():
    assert HTML.count("<svg") >= 40 and 'role="img"' in HTML


@pytest.mark.parametrize("doc", list(DOCS))
def test_every_chart_in_its_own_scroller(doc):
    d = DOCS[doc]
    assert d.count("<svg") == d.count('<div class="chart"><svg')
    assert ".chart{overflow-x:auto}.chart svg{display:block;min-width:640px}" in d


@pytest.mark.parametrize("doc", list(DOCS))
def test_every_th_has_scope_col(doc):
    d = DOCS[doc]
    assert len(re.findall(r"<th[ >]", d)) == d.count('<th scope="col"') > 0


@pytest.mark.parametrize("doc", list(DOCS))
def test_no_empty_table_headers(doc):
    assert not re.search(r"<th[^>]*></th>", DOCS[doc])


@pytest.mark.parametrize("doc", list(DOCS))
def test_no_negative_zero(doc):
    assert not NEG_ZERO.search(DOCS[doc])


def test_negative_zero_regex_works():
    assert NEG_ZERO.search(">-0<") and NEG_ZERO.search(" -0.0 ")
    assert not NEG_ZERO.search("2026-01-05") and not NEG_ZERO.search("-0.5")


@pytest.mark.parametrize("doc", list(DOCS))
def test_no_em_dash(doc):
    assert chr(0x2014) not in DOCS[doc]


def test_light_and_dark_themes():
    assert "prefers-color-scheme:dark" in HTML and "data-theme=dark" in HTML
    assert 'id="theme"' in HTML and "backdrop-filter" in HTML


def test_viewport_and_title():
    assert 'name="viewport"' in HTML and "<title>fuel-audit report</title>" in HTML


def test_fictional_company_and_framing():
    assert "Synthetic Fleet Co. (fictional)" in HTML
    assert "not a conclusion about what happened or who did it" in HTML


def test_story_is_shown():
    assert "Story found" in HTML and "Vehicle V07" in HTML and "card C09" in HTML


def test_overlap_note_in_overview():
    ov = HTML.split('<section id="overview">')[1].split("</section>")[0]
    assert "one transaction can show more than one pattern" in ov
    assert "never added together" in ov and "split by grade" in ov


def test_gallons_tiles_per_grade():
    assert '<div class="k">Gallons regular</div>' in HTML
    assert '<div class="k">Gallons diesel</div>' in HTML
    assert '<div class="k">Gallons</div>' not in HTML


def test_queue_explains_ranking():
    q = HTML.split('<section id="queue"')[1].split("</section>")[0]
    assert "DIFFERENT patterns" in q and "not a score" in q


def test_mpg_tab_has_a_chart_per_vehicle():
    m = HTML.split('<section id="mpg"')[1].split("</section>")[0]
    assert m.count('class="mpanel"') == 36 and m.count("data-m=") == 72
    assert '<button class="on" data-m="V07">' in m


def test_mpg_out_of_range_points_are_squares():
    m = HTML.split('<section id="mpg"')[1].split("</section>")[0]
    assert m.count('class="mk out"') == 7 and "(out of range)" in m


@pytest.mark.parametrize("rid", REVIEW_RULES + DATA_RULES)
def test_every_rule_listed(rid):
    assert f">{rid}</td>" in HTML


def test_finding_rows_carry_rule_for_filtering():
    assert len(re.findall(r'<tr data-rule="FA\d{3}">', HTML)) == 37


def test_costs_never_pool_gallons():
    c = HTML.split('<section id="costs"')[1].split("</section>")[0]
    assert ">Gallons regular</th>" in c and ">Gallons diesel</th>" in c
    assert ">Avg price regular</th>" in c


def test_bars_print_their_values():
    out = hbar([("a", 1, 1, "1 x"), ("b", 2, 2, "2 y")], "t")
    assert out.count("<rect") == 2 and ">1 x</text>" in out and ">2 y</text>" in out


def test_hbar_empty():
    assert "Nothing to show" in hbar([], "x") and "Nothing to show" in hbar([("a", 0, 1, "")],
                                                                           "x")


def test_columns_print_values():
    c = columns([("2026-01", 10.0, "$10.00"), ("2026-02", 5.0, "$5.00")], "t")
    assert c.count("<rect") == 2 and ">$10.00</text>" in c


def test_columns_empty():
    assert "Nothing to show" in columns([], "t")


def test_mpg_chart_shapes_and_range_lines():
    pts = [{"day": f"2026-01-{d:02d}", "mpg": v, "txn": f"T{d}"}
           for d, v in ((5, 17.0), (12, 12.0), (19, 22.0))]
    c = mpg_chart(pts, 13, 21, "t")
    assert c.count("<circle") == 1 and c.count('class="mk out"') == 2
    assert c.count('class="tgt"') == 2 and ">min 13<" in c and ">max 21<" in c


def test_mpg_chart_not_enough():
    assert "Not enough" in mpg_chart([{"day": "2026-01-05", "mpg": 17, "txn": "x"}], 13, 21, "t")


def test_html_escapes_text():
    out = to_html(run([txn(txn="<b>x</b>", vehicle="V9")]))
    assert "<b>x</b>" not in out and "&lt;b&gt;x&lt;/b&gt;" in out


def test_empty_input_renders():
    assert "No story found" in DOCS["empty"]


def test_report_is_deterministic():
    from fuel_audit import demo
    from fuel_audit.analysis import analyze
    from fuel_audit.loader import load_text
    from fuel_audit.policy import default_policy

    p = default_policy()
    d = load_text(demo.transactions_csv(), p, demo.vehicles_csv(), demo.telematics_csv())
    assert to_html(analyze(d, p)) == HTML


@pytest.mark.parametrize("name", ["overview-light.png", "mpg-dark.png"])
def test_screenshots_exist_and_are_png(name):
    data = (ROOT / "docs" / name).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 20_000


def test_missing_telematics_count_is_labelled_per_vehicle_day():
    # The count is vehicle-days, not calendar weekdays: 36 vehicles over 13 weeks.
    assert "Vehicle weekdays in service without a telematics row" in HTML
