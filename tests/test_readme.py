"""README claims are backed by real output: demo numbers, links, counts and the rule table."""

import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from fuel_audit import demo
from fuel_audit.analysis import analyze
from fuel_audit.loader import REQUIRED_COLUMNS, load_text
from fuel_audit.policy import default_policy
from fuel_audit.rules import RULES

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
FLAT = " ".join(README.split())
POLICY = default_policy()
DS = load_text(demo.transactions_csv(), POLICY, demo.vehicles_csv(), demo.telematics_csv())
AN = analyze(DS, POLICY)
T, C = AN.totals, AN.counts


def g(v):
    return f"{v:g}"


def test_first_line():
    assert README.splitlines()[0] == "# fuel-audit"


def test_badge_line_is_second_block():
    badge = README.split("\n\n")[1]
    assert badge.startswith("[![ci](https://github.com/chasebuilds/fuel-audit/actions/"
                            "workflows/ci.yml/badge.svg)](https://github.com/chasebuilds/"
                            "fuel-audit/actions)")


def test_top_section_order():
    order = ["**Who it's for:**", "**All data in this repository is synthetic.**",
             "**These are patterns to review, not conclusions.**",
             "![Overview of the fuel-audit report, light theme](docs/overview-light.png)",
             "(docs/mpg-dark.png)",
             "[Live example report](https://chasebuilds.github.io/fuel-audit/"
             "example-report.html)", "## What it answers"]
    at = [README.index(s) for s in order]
    assert at == sorted(at)


def test_who_its_for():
    who = README.split("**Who it's for:**")[1].split("\n\n")[0].lower()
    assert "fleet managers" in who and "fuel card" in who


def test_related_repos_line():
    assert "[freight-audit](https://github.com/chasebuilds/freight-audit)" in README
    assert "[route-opt](https://github.com/chasebuilds/route-opt)" in README


def test_framing_is_patterns_not_conclusions():
    assert "Nothing here says what happened or who did it" in FLAT
    assert "not anyone's conduct" in FLAT and "only if a pattern is confirmed" in FLAT


def test_fictional_company_and_no_brands():
    assert "Synthetic Fleet Co. (fictional)" in FLAT and "no real station brand" in FLAT


def test_feed_claim():
    assert f"{T['rows']} card rows from {T['first_day']} to {T['last_day']}; " \
        f"{T['error_rows']} have a data-quality error and leave the analysis, leaving " \
        f"{T['analyzed']}" in FLAT


def test_every_rule_fires_exactly_planted():
    found = Counter(i.rule for i in DS.issues) + Counter(f.rule for f in AN.findings)
    assert dict(found) == demo.PLANTED


def test_queue_claim():
    q = AN.queue[0]
    assert f"{T['review_findings']} review findings sit on {T['review_txns']} transactions " \
        f"in {T['vehicle_weeks']} vehicle-weeks" in FLAT
    assert f"{q['vehicle']} in {q['week']}, with {q['patterns']} different patterns " \
        f"({', '.join(q['rules'])}) on two fills" in FLAT
    assert len(q["txns"]) == 2


def test_story_claim():
    s = AN.story["vehicle"]
    assert f"Vehicle {s['vehicle']}'s MPG fell steadily from {g(s['first'])} to " \
        f"{g(s['last'])} ({g(s['drop_pct'])}% lower, {g(s['slope_per_week'])} MPG a week over " \
        f"{s['windows']} fill windows)" in FLAT
    assert f"expected {g(s['mpg_min'])} to {g(s['mpg_max'])} since {s['below_since']}" in FLAT
    assert f"median fill stayed at {g(s['fill_share_pct'])}% of the tank with none over " \
        "capacity" in FLAT and s["over_capacity"] == 0


def test_card_claim():
    c = AN.story["card"]
    assert f"card {c['card']} shows {c['fills']} fills over tank capacity on vehicle " \
        f"{c['vehicles'][0]}, and none of that vehicle's {c['windows']} scored MPG windows" \
        in FLAT and c["mpg_flags"] == 0


def test_cost_claim():
    gal = T["gallons"]
    assert f"${T['dollars']:,.2f} for {gal['regular']:,.1f} gallons of regular, " \
        f"{gal['diesel']:,.1f} of diesel and {gal['premium']:,.1f} of premium, over " \
        f"{T['telematics_miles']:,.0f} telematics miles" in FLAT


def test_savings_claim():
    s = AN.savings
    assert f"${s['total_once']:,.2f} if every pattern were confirmed" in FLAT
    assert f"(FA007) are the largest share at ${s['by_rule']['FA007']['dollars']:,.2f}" in FLAT
    assert max(s["by_rule"], key=lambda r: s["by_rule"][r]["dollars"]) == "FA007"


def test_not_checked_claim():
    assert f"{C['odometer_missing']} fills have no odometer entry, {C['price_not_compared']} " \
        f"prices had too few nearby fills that day to compare, " \
        f"{C['weekdays_without_telematics']} vehicle working days have no telematics row, and " \
        f"{C['windows_skipped']} MPG windows were skipped" in FLAT


def test_planted_sentence_matches_generator():
    p = demo.PLANTED
    assert all(p[f"DQ00{n}"] == 2 for n in range(1, 7))
    for rule in ("FA002", "FA004", "FA005", "FA006", "FA007", "FA008", "FA009", "FA010"):
        assert f"`{rule}` {p[rule]}" in FLAT, rule
    assert f"`FA001` {p['FA001']} (5 of them on card {demo.CARD_STORY})" in FLAT
    assert f"`FA003` {p['FA003']} (all on {demo.STORY_VEHICLE})" in FLAT


def test_demo_span_claim():
    assert "13 weeks, 36 vehicles at three yards" in FLAT
    assert demo.DAYS == 91 and len(demo.FLEET) == 36 and len(demo.YARDS) == 3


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


def test_rule_ranges_stated():
    assert "`FA001` to `FA010`" in FLAT and "`DQ001` to `DQ006`" in FLAT


@pytest.mark.parametrize("cmd", ["demo", "check", "report", "policy", "rules"])
def test_quickstart_commands_exist(cmd):
    assert f"fuel-audit {cmd}" in README


@pytest.mark.parametrize("name", ["transactions.csv", "vehicles.csv", "telematics.csv",
                                  "policy.toml", "out/report.html", "out/findings.csv"])
def test_committed_example_paths_exist(name):
    assert (ROOT / "examples" / "demo" / name).exists()


def test_readme_input_columns_match_the_loader():
    section = README.split("## Input")[1].split("## Definitions")[0]
    for col in REQUIRED_COLUMNS:
        assert col in section


@pytest.mark.parametrize("term", ["fill", "telematics odometer", "MPG window", "MPG trend",
                                  "haversine", "route box", "area median", "shift hours",
                                  "clock", "vehicle-week", "review queue",
                                  "savings if confirmed", "story"])
def test_definitions_table_has_term(term):
    assert f"| {term} |" in README


@pytest.mark.parametrize("key,val", [("mpg_window_fills", 3), ("price_area_miles", 30),
                                     ("price_min_n", 3), ("story_min_drop_pct", 15),
                                     ("story_min_windows", 8)])
def test_definitions_quote_policy_defaults(key, val):
    assert getattr(POLICY, key) == val and f"`{key}` ({val}" in FLAT


@pytest.mark.parametrize("text,value", [
    ("beyond `tank_tolerance_pct` (5%)", POLICY.tank_tolerance_pct == 5),
    ("more than 5 gallons within 30 telematics miles",
     POLICY.close_fill_gallons == 5 and POLICY.close_fill_miles == 30),
    ("far from base (over 40 miles)", POLICY.far_from_base_miles == 40),
    ("over 10 miles outside the route box", POLICY.route_margin_miles == 10),
    ("within 10 minutes", POLICY.duplicate_minutes == 10),
    ("by over 25 miles", POLICY.odometer_tolerance_miles == 25),
    ("more than 12% above", POLICY.price_above_median_pct == 12),
    ("06:00 to 19:00", (POLICY.shift_start, POLICY.shift_end) == (360, 1140)),
    ("`amount_tolerance` ($0.02)", POLICY.amount_tolerance == 0.02)])
def test_rule_text_matches_policy(text, value):
    assert text in FLAT and value


def test_no_estimate_rules_named():
    from fuel_audit.analysis import NO_ESTIMATE

    assert NO_ESTIMATE == ("FA004", "FA005", "FA008")
    assert "FA004, FA005 and FA008 carry no estimate" in FLAT


def test_no_estimate_rules_have_zero_savings_and_say_so():
    from fuel_audit.analysis import NO_ESTIMATE
    from fuel_audit.reports import to_text

    hits = [f for f in AN.findings if f.rule in NO_ESTIMATE]
    assert {f.rule for f in hits} == set(NO_ESTIMATE) and all(f.savings == 0 for f in hits)
    text = to_text(AN)
    assert all(any(ln.startswith(r) and "not estimated" in ln for ln in text.splitlines())
               for r in NO_ESTIMATE)
