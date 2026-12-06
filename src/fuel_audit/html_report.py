"""Self-contained HTML report: inline SVG charts, tabs, light and dark, no external assets.

Tabs are chosen with a ?tab= query (and ?theme=light or dark), never a #hash, so a link or a
headless screenshot can open any tab directly. Every chart prints its values or marks its
points with shapes as well as colour, and sits in its own horizontal scroller.
"""

from __future__ import annotations

from datetime import date
from html import escape
from typing import Any

from fuel_audit import __version__
from fuel_audit._style import CSS as BASE_CSS
from fuel_audit.analysis import NO_ESTIMATE, Analysis, rule_counts
from fuel_audit.model import GRADES
from fuel_audit.reports import NOTE, gallons_text, money, num
from fuel_audit.rules import DATA_RULES, REVIEW_RULES, RULES
from fuel_audit.timeparse import clock

TABS = (("overview", "Overview"), ("queue", "Review queue"), ("mpg", "MPG"),
        ("costs", "Costs"), ("findings", "Findings"), ("data", "Data quality"))

EXTRA_CSS = """
.vline{stroke:var(--muted);stroke-width:1.2;stroke-dasharray:2 3}
.ln.dash{stroke-dasharray:6 4}
.mk{fill:var(--blue)}.mk.out{fill:var(--bad)}
.vtabs{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
.vtabs button{border:1px solid var(--edge);background:var(--pill);color:var(--ink);
border-radius:999px;padding:4px 12px;font:inherit;font-size:12px;cursor:pointer}
.vtabs button.on{background:var(--pill-on);color:var(--pill-on-ink)}
.callout{border-left:4px solid var(--accent);padding:8px 14px;margin:0 0 14px;font-size:14px}
.chart{overflow-x:auto}.chart svg{display:block;min-width:640px}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,640px),1fr));gap:16px}
.two>div{min-width:0}
.two h3,.chartbox h3{font-size:14px;margin:0 0 8px}
.tag{display:inline-block;padding:0 7px;margin:0 3px 2px 0;border-radius:999px;font-size:11px;
border:1px solid var(--edge);background:var(--pill)}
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
group('#mfilter','data-m','.mpanel');
document.querySelectorAll('#rfilter button').forEach(function(b){
b.addEventListener('click',function(){var r=b.getAttribute('data-k');
document.querySelectorAll('#rfilter button').forEach(function(x){x.classList.toggle('on',x===b);});
document.querySelectorAll('#findtable tbody tr').forEach(function(tr){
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
         right: int = 150) -> str:
    """Horizontal bars from zero. Each item is (label, value, colour index, value text); the
    value text is printed beside every bar, so colour is never the only signal."""
    if not items or max(v for _, v, _, _ in items) <= 0:
        return '<p class="note">Nothing to show.</p>'
    w, row = 640, 24
    top = max(v for _, v, _, _ in items)
    p = []
    for i, (label, v, c, text) in enumerate(items):
        y = 4 + row * i
        bw = (w - left - right) * max(v, 0) / top
        p.append(f'<text class="muted" x="{left - 8}" y="{y + 15}" text-anchor="end">'
                 f'{_e(label)}</text><rect class="bar b{c}" x="{left}" y="{y + 3}" '
                 f'width="{max(bw, 1.5):.1f}" height="{row - 8}" rx="4"><title>{_e(label)}: '
                 f'{_e(text)}</title></rect><text x="{left + bw + 6:.1f}" y="{y + 15}">'
                 f'{_e(text)}</text>')
    return _svg(w, 8 + row * len(items), aria, "".join(p))


def columns(values: list[tuple[str, float, str]], aria: str) -> str:
    """Vertical bars with the value printed above each one."""
    if not values or max(v for _, v, _ in values) <= 0:
        return '<p class="note">Nothing to show.</p>'
    w, h, left, bottom, top_pad = 640, 200, 16, 24, 22
    peak = max(v for _, v, _ in values) * 1.05
    plot = h - bottom - top_pad
    step = (w - left - 8) / len(values)
    p = [f'<line class="axis" x1="{left}" x2="{w - 8}" y1="{top_pad + plot}" '
         f'y2="{top_pad + plot}"/>']
    for i, (label, v, text) in enumerate(values):
        x = left + i * step
        bh = plot * max(v, 0) / peak
        p.append(f'<rect class="bar b1" x="{x + 6:.1f}" y="{top_pad + plot - bh:.1f}" '
                 f'width="{max(step - 12, 1):.1f}" height="{bh:.1f}" rx="3"><title>'
                 f'{_e(label)}: {_e(text)}</title></rect>'
                 f'<text x="{x + step / 2:.1f}" y="{top_pad + plot - bh - 6:.1f}" '
                 f'text-anchor="middle">{_e(text)}</text>'
                 f'<text class="muted" x="{x + step / 2:.1f}" y="{h - 8}" '
                 f'text-anchor="middle">{_e(label)}</text>')
    return _svg(w, h, aria, "".join(p))


def mpg_chart(points: list[dict[str, Any]], lo: float, hi: float, aria: str) -> str:
    """Window MPG over time. In-range windows are circles, out-of-range windows are squares,
    and the expected range is two dashed lines with their values printed."""
    if len(points) < 2:
        return '<p class="note">Not enough fill windows to chart.</p>'
    w, h, left, right, top_pad, bottom = 700, 260, 40, 70, 14, 28
    days = [date.fromisoformat(x["day"]) for x in points]
    d0, span = days[0], max((days[-1] - days[0]).days, 1)
    vals = [x["mpg"] for x in points]
    ymin = min(min(vals), lo) * 0.92
    ymax = max(max(vals), hi) * 1.05
    plot = h - top_pad - bottom

    def xy(d: date, v: float) -> tuple[float, float]:
        return (left + (w - left - right) * (d - d0).days / span,
                top_pad + plot * (1 - (v - ymin) / (ymax - ymin)))

    p = []
    step = 2 if ymax - ymin < 20 else 5
    tick = int(ymin // step + 1) * step
    while tick < ymax:
        y = xy(d0, tick)[1]
        p.append(f'<line class="axis" x1="{left}" x2="{w - right}" y1="{y:.1f}" y2="{y:.1f}"/>'
                 f'<text class="muted" x="{left - 6}" y="{y + 4:.1f}" text-anchor="end">'
                 f'{tick:g}</text>')
        tick += step
    for v, name in ((lo, "min"), (hi, "max")):
        y = xy(d0, v)[1]
        p.append(f'<line class="tgt" x1="{left}" x2="{w - right}" y1="{y:.1f}" y2="{y:.1f}">'
                 f'<title>expected {name} {v:g} MPG</title></line>'
                 f'<text x="{w - right + 6}" y="{y + 4:.1f}">{name} {v:g}</text>')
    path = " ".join(f'{"M" if i == 0 else "L"}{xy(d, v)[0]:.1f},{xy(d, v)[1]:.1f}'
                    for i, (d, v) in enumerate(zip(days, vals, strict=True)))
    p.append(f'<path class="ln l1" d="{path}"/>')
    for d, x in zip(days, points, strict=True):
        cx, cy = xy(d, x["mpg"])
        out = not lo <= x["mpg"] <= hi
        tip = (f'<title>{_e(x["day"])} fill {_e(x["txn"])}: {num(x["mpg"], 2)} MPG'
               f'{" (out of range)" if out else ""}</title>')
        if out:
            p.append(f'<rect class="mk out" x="{cx - 4:.1f}" y="{cy - 4:.1f}" width="8" '
                     f'height="8">{tip}</rect>')
        else:
            p.append(f'<circle class="mk" cx="{cx:.1f}" cy="{cy:.1f}" r="3.5">{tip}</circle>')
    last = None
    for d in days:
        if last is None or (d - last).days >= 14:
            last = d
            p.append(f'<text class="muted" x="{xy(d, ymin)[0]:.1f}" y="{h - 8}" '
                     f'text-anchor="middle">{d.isoformat()[5:]}</text>')
    return _svg(w, h, aria, "".join(p))


def _gal_cells(g: dict[str, float], grades: list[str]) -> list[str]:
    return [gal(g.get(k, 0.0)) for k in grades]


def gal(v: float) -> str:
    return f"{v:,.1f}"


def to_html(an: Analysis) -> str:
    t, c, pol = an.totals, an.counts, an.policy
    grades = [g for g in GRADES if t["gallons"].get(g)] or ["regular"]
    tiles = "".join([
        _tile("Rows in file", f"{t['rows']:,}"), _tile("Analyzed", f"{t['analyzed']:,}"),
        _tile("Left out (data error)", str(t["error_rows"])),
        _tile("Review findings", str(t["review_findings"]), True),
        _tile("Transactions with a pattern", str(t["review_txns"])),
        _tile("Vehicle-weeks to review", str(t["vehicle_weeks"]), True)])
    gal_tiles = "".join([
        _tile("Spend", money(t["dollars"])),
        _tile("Savings if confirmed", money(t["savings_once"]), True),
        *(_tile(f"Gallons {g}", gal(t["gallons"][g])) for g in grades),
        _tile("Telematics miles", f"{t['telematics_miles']:,.0f}")])
    overlap = (
        f'<p class="note">{t["rows"]:,} card rows; {t["error_rows"]} have a data-quality error '
        f'and leave the analysis, leaving {t["analyzed"]:,}. {t["review_findings"]} review '
        f'findings sit on {t["review_txns"]} transactions, because one transaction can show '
        f'more than one pattern, and they group into {t["vehicle_weeks"]} vehicle-weeks '
        f'({t["multi_pattern_weeks"]} with more than one pattern). Savings count each '
        "transaction once, at its largest estimate, and only if the pattern is confirmed. "
        "Dollars, gallons and miles are never added together, and gallons are split by grade "
        "because diesel and gasoline are different products.</p>")
    story = (f'<p class="callout"><b>Story found.</b> {_e(an.story["text"])}</p>'
             if an.story else '<p class="note">No story found by the story finder.</p>')
    counts = rule_counts(an)
    sv = an.savings["by_rule"]
    rule_bars = hbar([(f"{r} {RULES[r].title[:28]}", counts[r], 0, str(counts[r]))
                      for r in REVIEW_RULES], "Review findings by pattern", 250)
    save_bars = hbar([(r, sv[r]["dollars"], 2, money(sv[r]["dollars"]))
                      for r in REVIEW_RULES if sv[r]["dollars"] > 0],
                     "Potential savings if confirmed, by pattern", 70)
    q_rows = [[q["rank"], q["vehicle"], q["week"], q["type"], q["department"],
               " ".join(q["cards"]), " ".join(q["rules"]), q["patterns"], q["findings"],
               money(q["savings"])] for q in an.queue]
    q_top = hbar([(f'{q["vehicle"]} {q["week"]}', q["patterns"], 4 if q["patterns"] > 1 else 1,
                   f'{q["patterns"]} pattern{"s" if q["patterns"] > 1 else ""}: '
                   + " ".join(q["rules"])) for q in an.queue[:10]],
                 "Top ten vehicle-weeks by distinct patterns", 130, 250)
    mpg_by = {m["vehicle"]: m for m in an.mpg}
    first = an.story["vehicle"]["vehicle"] if an.story and an.story["vehicle"] else (
        an.mpg[0]["vehicle"] if an.mpg else "")
    order = ([first] if first else []) + [m["vehicle"] for m in an.mpg if m["vehicle"] != first]
    mbuttons = "".join(f'<button class="{"on" if i == 0 else ""}" data-m="{_e(v)}">{_e(v)}'
                       "</button>" for i, v in enumerate(order))
    mpanels = "".join(
        f'<div class="mpanel" data-m="{_e(v)}"{"" if i == 0 else " hidden"}>'
        f'<h3>{_e(v)} ({_e(mpg_by[v]["type"])}), expected {mpg_by[v]["mpg_min"]:g} to '
        f'{mpg_by[v]["mpg_max"]:g} MPG</h3>'
        + mpg_chart(mpg_by[v]["points"], mpg_by[v]["mpg_min"], mpg_by[v]["mpg_max"],
                    f"MPG between fills for {v}") + "</div>" for i, v in enumerate(order))
    m_rows = [[m["vehicle"], m["type"], m["department"], f"{m['mpg_min']:g} to {m['mpg_max']:g}",
               m["windows"], num(m["first"]), num(m["last"]), f"{num(m['change_pct'])}%",
               num(m["slope_per_week"], 2), m["below"], m["above"]] for m in an.mpg]
    slope_bars = hbar([(m["vehicle"], -m["change_pct"], 4 if m["vehicle"] == first else 1,
                        f"{num(-m['change_pct'])}% lower") for m in sorted(
                            an.mpg, key=lambda m: m["change_pct"])[:8] if m["change_pct"] < 0],
                      "Largest falls in MPG, first third against last third", 60)
    costs = an.costs
    dept_bars = hbar([(r["key"], r["dollars"], 0, money(r["dollars"]))
                      for r in costs["department"]], "Spend by department", 110)
    month_cols = columns([(r["key"], r["dollars"], money(r["dollars"]))
                          for r in costs["month"]], "Spend by month")
    gal_heads = [f"Gallons {g}" for g in grades]
    dept_rows = [[r["key"], r["vehicles"], r["txns"], money(r["dollars"]),
                  *_gal_cells(r["gallons"], grades)] for r in costs["department"]]
    month_rows = [[r["key"], r["txns"], money(r["dollars"]), *_gal_cells(r["gallons"], grades),
                   *(num(r["price"].get(g), 3) for g in grades)] for r in costs["month"]]
    veh_rows = [[r["key"], r["type"], r["department"], r["txns"], money(r["dollars"]),
                 gallons_text(r["gallons"]), num(r["miles"])] for r in costs["vehicle"]]
    veh_bars = hbar([(r["key"], r["dollars"], 1, money(r["dollars"])) for r in sorted(
        costs["vehicle"], key=lambda r: -r["dollars"])[:12]], "Twelve highest-spend vehicles", 60)
    rule_rows = [[r, RULES[r].title, counts[r], "not estimated" if r in NO_ESTIMATE
                  else money(sv[r]["dollars"])] for r in REVIEW_RULES]
    card_rows = [[x["card"], ", ".join(x["vehicles"]),
                  " ".join(f"{k} x{v}" for k, v in x["rules"].items()) or "-", x["txns"],
                  x["findings"]] for x in an.cards]
    by_line = {x.line: x for x in an.dataset.txns}
    filt = '<button class="on" data-k="all">all</button>' + "".join(
        f'<button data-k="{r}">{r}</button>' for r in REVIEW_RULES if counts[r])
    f_rows = [[f.line, f.txn, f.vehicle, by_line[f.line].card, by_line[f.line].driver,
               by_line[f.line].raw.get("timestamp", ""), f.rule, f.text, money(f.savings)]
              for f in an.findings]
    dq_rows = [[r, RULES[r].title, counts[r]] for r in DATA_RULES]
    dq_list = [[i.line, i.txn or "-", i.vehicle or "-", i.rule, i.field, i.text]
               for i in an.dataset.issues]
    noise = [
        ["Odometer not entered", c["odometer_missing"], "FA008 not checked on that fill"],
        ["Odometer entered on a day without telematics", c["odometer_no_telematics"],
         "only the going-backwards half of FA008 checked"],
        ["Vehicle weekdays in service without a telematics row",
         c["weekdays_without_telematics"],
         "the odometer carries over from the latest earlier day"],
        ["Telematics days without a route box", c["routes_without_box"],
         "FA005 cannot use the route on those days"],
        ["Far merchant on a day without a route box", c["location_not_checkable"],
         "FA005 not checked"],
        ["Price without enough nearby fills that day", c["price_not_compared"],
         f"FA010 needs {pol.price_min_n} other fills of the grade within "
         f"{pol.price_area_miles:g} miles"],
        ["Fill pairs without a telematics odometer", c["close_not_checkable"],
         "FA002 not checked"],
        ["MPG windows scored", c["windows_scored"], "FA003"],
        ["MPG windows skipped", c["windows_skipped"],
         "a fill already FA001 or FA002, a data error inside, or no odometer"]]
    noise = [[a, e, n] for a, n, e in noise]
    nav = "".join(f'<a href="?tab={k}" data-tab="{k}">{v}</a>' for k, v in TABS)
    head = ('<header><div><h1>fuel-audit report</h1><div class="sub">Synthetic Fleet Co. '
            f'(fictional), {_e(pol.name)}, {_e(t["first_day"] or "-")} to '
            f'{_e(t["last_day"] or "-")}, fuel-audit {__version__}</div></div><nav>{nav}'
            '<button id="theme" type="button">Theme</button></nav></header>')
    shift = f"{clock(pol.shift_start)} to {clock(pol.shift_end)}"
    sections = f"""
<section id="overview"><div class="panel"><h2>Overview</h2>{overlap}
<div class="tiles">{tiles}</div>
<div class="tiles" style="margin-top:12px">{gal_tiles}</div></div>
<div class="panel"><h2>Story</h2>{story}</div>
<div class="panel"><h2>Patterns to review</h2><p class="note">Each finding is something worth
a second look, not a conclusion about what happened or who did it.</p>
<div class="two"><div><h3>Findings by pattern</h3>{rule_bars}</div>
<div><h3>Potential savings if confirmed</h3>{save_bars}</div></div></div>
</section>
<section id="queue" hidden><div class="panel"><h2>Review queue</h2><p class="note">One row per
vehicle and ISO week that has at least one pattern, ranked by the number of DIFFERENT patterns,
then findings, then potential savings. It is an order to read in, not a score of anyone's
conduct: several unrelated patterns in one week deserve a look first, and each can still have
an ordinary explanation.</p>{q_top}</div>
<div class="panel"><h2>Every vehicle-week</h2>
{_table(["Rank", "Vehicle", "Week", "Type", "Department", "Cards", "Rules", "Patterns",
         "Findings", "Savings if confirmed"], q_rows, 7)}</div></section>
<section id="mpg" hidden><div class="panel"><h2>MPG between fills</h2><p class="note">Each point
is the telematics miles over the last {pol.mpg_window_fills} fills divided by the gallons they
bought. Circles are in the vehicle's expected range, squares are outside it; the dashed lines
are the range. Windows that hold an over-capacity or close fill are skipped.</p>
<div class="vtabs" id="mfilter">{mbuttons}</div>{mpanels}</div>
<div class="panel"><h2>Largest falls</h2>{slope_bars}</div>
<div class="panel"><h2>Every vehicle</h2><p class="note">First and last: median MPG of the first
and last third of the vehicle's windows. Per week: least-squares slope in MPG a week.</p>
{_table(["Vehicle", "Type", "Department", "Expected", "Windows", "First", "Last", "Change",
         "Per week", "Below", "Above"], m_rows, 4)}</div></section>
<section id="costs" hidden><div class="panel"><h2>Cost by department</h2><p class="note">Dollars
of analyzed transactions. Gallons are shown per grade and never pooled across grades.</p>
{dept_bars}{_table(["Department", "Vehicles", "Transactions", "Dollars", *gal_heads],
                   dept_rows, 1)}</div>
<div class="panel"><h2>Cost by month</h2>{month_cols}
{_table(["Month", "Transactions", "Dollars", *gal_heads,
         *(f"Avg price {g}" for g in grades)], month_rows, 1)}</div>
<div class="panel"><h2>Cost by vehicle</h2>{veh_bars}
{_table(["Vehicle", "Type", "Department", "Transactions", "Dollars", "Gallons",
         "Telematics miles"], veh_rows, 3)}</div></section>
<section id="findings" hidden><div class="panel"><h2>Patterns</h2><p class="note">Savings are
potential, only if a pattern is confirmed; a transaction with two patterns appears in both
rows, so this column overlaps. Shift hours are {_e(shift)} on working days.</p>
{_table(["Rule", "Pattern", "Findings", "Savings if confirmed"], rule_rows, 2)}</div>
<div class="panel"><h2>Cards</h2><p class="note">Cards with a pattern, and cards used on more
than one vehicle.</p>{_table(["Card", "Vehicles", "Rules", "Transactions", "Findings"],
                             card_rows, 3)}</div>
<div class="panel"><h2>Every finding</h2><div class="filters" id="rfilter">{filt}</div>
{_table(["Line", "Txn", "Vehicle", "Card", "Driver", "Timestamp", "Rule", "Text",
         "Savings if confirmed"], f_rows, 8, [f.rule for f in an.findings], "findtable")}
</div></section>
<section id="data" hidden><div class="panel"><h2>Data-quality rules</h2><p class="note">A row
with one of these errors cannot be trusted and leaves every total and check.</p>
{_table(["Rule", "Title", "Rows"], dq_rows, 2)}
{_table(["Line", "Txn", "Vehicle", "Rule", "Field", "Text"], dq_list, 6)}</div>
<div class="panel"><h2>Gaps and what was not checked</h2><p class="note">Ordinary noise in fleet
data. These are counts, not findings.</p>{_table(["What", "Effect", "Count"], noise, 2)}</div>
</section>"""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>fuel-audit report</title><style>{BASE_CSS}{EXTRA_CSS}</style></head><body>"
            f'<div class="wrap">{head}{sections}<footer>{_e(NOTE)}</footer></div>'
            f"<script>{JS}</script></body></html>\n")
