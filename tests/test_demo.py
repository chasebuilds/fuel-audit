"""The generator is seeded, plants each rule an exact number of times and nothing else fires."""

import csv
import io
import re
from collections import Counter
from datetime import date

import pytest

from fuel_audit import demo
from fuel_audit.analysis import analyze
from fuel_audit.geo import haversine
from fuel_audit.loader import load_text
from fuel_audit.policy import default_policy
from fuel_audit.rules import RULES

POLICY = default_policy()
SEEDS = [demo.SEED, 1, 2, 3, 4]


def _an(seed):
    d = load_text(demo.transactions_csv(seed), POLICY, demo.vehicles_csv(),
                  demo.telematics_csv(seed))
    return analyze(d, POLICY)


ANS = {s: _an(s) for s in SEEDS}
AN = ANS[demo.SEED]
TEXT = demo.transactions_csv()
ROWS = list(csv.DictReader(io.StringIO(TEXT)))
TEL = list(csv.DictReader(io.StringIO(demo.telematics_csv())))


def found(an):
    return Counter(i.rule for i in an.dataset.issues) + Counter(f.rule for f in an.findings)


def test_planted_covers_every_rule():
    assert set(demo.PLANTED) == set(RULES)


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("rule", list(RULES))
def test_rule_fires_exactly_its_planted_count(seed, rule):
    assert found(ANS[seed])[rule] == demo.PLANTED[rule]


@pytest.mark.parametrize("seed", SEEDS)
def test_nothing_else_fires(seed):
    assert sum(found(ANS[seed]).values()) == sum(demo.PLANTED.values()) == 49


@pytest.mark.parametrize("seed", SEEDS)
def test_story_found_on_every_seed(seed):
    s = ANS[seed].story
    assert s["vehicle"]["vehicle"] == demo.STORY_VEHICLE
    assert s["card"]["card"] == demo.CARD_STORY and s["card"]["vehicles"] == [demo.CARD_VEHICLE]


@pytest.mark.parametrize("seed", SEEDS)
def test_story_vehicle_fills_stay_normal(seed):
    s = ANS[seed].story["vehicle"]
    assert s["over_capacity"] == 0 and s["max_share_pct"] < 100 and 35 < s["fill_share_pct"] < 75


@pytest.mark.parametrize("seed", SEEDS)
def test_card_story_vehicle_mpg_in_range(seed):
    assert ANS[seed].story["card"]["mpg_flags"] == 0


@pytest.mark.parametrize("seed", SEEDS)
def test_low_mpg_only_on_story_vehicle(seed):
    assert {f.vehicle for f in ANS[seed].findings if f.rule == "FA003"} == {demo.STORY_VEHICLE}


@pytest.mark.parametrize("seed", SEEDS)
def test_over_capacity_mostly_on_story_card(seed):
    an = ANS[seed]
    by_line = {t.line: t for t in an.dataset.txns}
    cards = Counter(by_line[f.line].card for f in an.findings if f.rule == "FA001")
    assert cards[demo.CARD_STORY] == 5 and sum(cards.values()) == 6


def test_same_seed_same_bytes():
    assert demo.transactions_csv(demo.SEED) == TEXT
    assert demo.build(demo.SEED)[0][5].gallons == demo.build(demo.SEED)[0][5].gallons


def test_other_seed_differs():
    assert demo.transactions_csv(7) != TEXT and demo.telematics_csv(7) != demo.telematics_csv()


def test_header_is_the_documented_columns():
    assert TEXT.splitlines()[0] == ("txn,card,vehicle,driver,timestamp,merchant,merchant_name,"
                                    "merchant_lat,merchant_lon,grade,gallons,unit_price,amount,"
                                    "odometer")


def test_ids_are_synthetic_shaped():
    assert all(re.fullmatch(r"T\d{5}", r["txn"]) for r in ROWS)
    assert all(re.fullmatch(r"D\d{3}", r["driver"]) for r in ROWS)
    assert all(re.fullmatch(r"C\d{2}", r["card"]) for r in ROWS)


def test_rows_sorted_by_time():
    good = [r["timestamp"][:19] for r in ROWS if re.fullmatch(r"2026-\d\d-\d\dT.*", r["timestamp"])
            and not r["timestamp"].startswith("2026-02-30")]
    assert good == sorted(good)


def test_span_and_size():
    assert AN.totals["first_day"] == "2026-01-05" and AN.totals["last_day"] == "2026-04-03"
    assert 800 < len(ROWS) < 1000 and len(TEL) > 2000


def test_daylight_saving_offsets():
    offs = {r["timestamp"][10:11] + r["timestamp"][-6:] for r in ROWS
            if re.fullmatch(r"2026-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d", r["timestamp"])}
    assert offs == {"T-06:00", "T-05:00"}
    for r in ROWS:
        if re.fullmatch(r"2026-\d\d-\d\dT.*-0[56]:00", r["timestamp"]):
            before = r["timestamp"][:10] < "2026-03-08"
            assert r["timestamp"].endswith("-06:00" if before else "-05:00")


def test_partial_fills_exist():
    fills, _ = demo.build()
    assert sum(f.kind == "partial" for f in fills) > 20


def test_missing_odometer_entries_exist():
    assert sum(1 for r in ROWS if not r["odometer"]) > 40


def test_telematics_gaps_exist_and_never_two_working_days_running():
    days: dict[str, list[date]] = {}
    for r in TEL:
        days.setdefault(r["vehicle"], []).append(date.fromisoformat(r["date"]))
    assert AN.counts["weekdays_without_telematics"] > 20
    for v, ds in days.items():
        work = [d for d in ds]
        for a, b in zip(work, work[1:], strict=False):
            gap = sum(1 for k in range((b - a).days - 1)
                      if date.fromordinal(a.toordinal() + k + 1).weekday() < 5)
            assert gap <= 1, (v, a, b)


def test_some_vehicles_report_no_route_box():
    assert {r["vehicle"] for r in TEL if not r["min_lat"]} == set(demo.NO_BOX)


def test_shared_card():
    card, vs = demo.SHARED_CARD
    # A planted DQ002 row can carry a mistyped vehicle id on this card; it is not a vehicle.
    assert {r["vehicle"] for r in ROWS if r["card"] == card and r["vehicle"] in demo.SPEC} \
        == set(vs)


def test_long_route_trucks_fill_far_from_base_inside_route():
    far = [r for r in ROWS if r["merchant"] in {m.id for m in demo.BY_REGION["highway"]}
           and demo.SPEC.get(r["vehicle"]) and demo.SPEC[r["vehicle"]].long_route]
    assert len(far) > 5
    assert not [f for f in AN.findings if f.rule == "FA005"
                and demo.SPEC[f.vehicle].long_route]


def test_late_and_retired_vehicles():
    late = [r for r in ROWS if r["vehicle"] == demo.LATE_VEHICLE]
    assert late and min(r["timestamp"][:10] for r in late) >= demo.LATE_START.isoformat()
    tel = [r for r in TEL if r["vehicle"] == demo.RETIRED_VEHICLE]
    assert max(r["date"] for r in tel) <= demo.RETIRED_END.isoformat()


def test_price_differs_by_area():
    by_region = {}
    for r in ROWS:
        m = next((m for m in demo.MERCHANTS if m.id == r["merchant"]), None)
        if m and r["grade"] == "regular" and r["timestamp"].startswith("2026-01-1"):
            by_region.setdefault(m.region, []).append(float(r["unit_price"]))
    means = {k: sum(v) / len(v) for k, v in by_region.items() if v}
    assert means["central"] > means["north"] > means["south"]


def test_merchants_are_fictional_and_unbranded():
    names = [m.name for m in demo.MERCHANTS]
    assert len(set(names)) == len(names) == 21
    for n in names:
        assert re.fullmatch(r"[A-Z][a-z]+( [A-Z][a-z]+)? (Fuel Stop|Corner Fuel|Fuel Depot)", n)


def test_merchants_near_their_yard():
    for m in demo.MERCHANTS:
        centre = demo.HIGHWAY if m.region == "highway" else demo.YARDS[m.region]
        assert haversine(m.lat, m.lon, *centre) < 15


def test_story_is_not_hard_coded():
    import fuel_audit.analysis as a
    import fuel_audit.checks as c

    for mod in (a, c):
        text = open(mod.__file__, encoding="utf-8").read()
        assert "V07" not in text and "C09" not in text and "V09" not in text
        assert "2026" not in text


def test_story_mpg_falls_steadily():
    vals = [demo.story_mpg(d) for d in range(demo.DAYS)]
    assert vals == sorted(vals, reverse=True) and vals[0] > 17 and vals[-1] < 11


def test_cluster_week_has_three_patterns():
    top = AN.queue[0]
    assert top["vehicle"] == demo.CLUSTER_VEHICLE and top["patterns"] == 3


def test_planted_data_rows_avoid_story_vehicles():
    bad = {i.line for i in AN.dataset.issues}
    assert not any(t.vehicle in (demo.STORY_VEHICLE, demo.CARD_VEHICLE) for t in AN.dataset.txns
                   if t.line in bad)


def test_write_demo_files(tmp_path):
    files = demo.write_demo(tmp_path / "d")
    names = sorted(p.relative_to(tmp_path / "d").as_posix() for p in files)
    assert names == ["out/findings.csv", "out/report.html", "out/report.json", "out/report.txt",
                     "policy.toml", "telematics.csv", "transactions.csv", "vehicles.csv"]


def test_write_demo_inputs_only(tmp_path):
    files = demo.write_demo(tmp_path / "d", inputs_only=True)
    assert len(files) == 4 and not (tmp_path / "d" / "out" / "report.html").exists()


def test_write_demo_uses_lf(tmp_path):
    for p in demo.write_demo(tmp_path / "d", inputs_only=True):
        assert b"\r" not in p.read_bytes()


def test_vehicles_csv_shape():
    rows = list(csv.DictReader(io.StringIO(demo.vehicles_csv())))
    assert len(rows) == 36 and {r["fuel_grade"] for r in rows} == {"regular", "diesel"}
    assert {r["department"] for r in rows} == set(demo.DEPARTMENTS)


def test_offset_on():
    assert demo.offset_on(date(2026, 3, 7)) == -360 and demo.offset_on(demo.DST_DAY) == -300


def test_card_of():
    assert demo.card_of("V05") == "C05" and demo.card_of("V31") == "C30"


def _fit(ws):
    xs = [(w.day - ws[0].day).days / 7 for w in ws]
    ys = [w.mpg for w in ws]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sum((x - mx) ** 2
                                                                           for x in xs)
    sse = sum((y - my - b * (x - mx)) ** 2 for x, y in zip(xs, ys, strict=True))
    return 1 - sse / sum((y - my) ** 2 for y in ys)


@pytest.mark.parametrize("seed", SEEDS)
def test_story_decline_is_not_a_perfect_line(seed):
    # A real fleet's MPG between fills bounces with pump click-off, fill time of day and weather;
    # a fit near R^2 = 1 would only show the generator's formula.
    r2 = _fit(ANS[seed].review.windows[demo.STORY_VEHICLE])
    assert 0.6 < r2 < 0.97


@pytest.mark.parametrize("seed", SEEDS)
def test_ordinary_vehicles_mpg_windows_vary(seed):
    cvs = []
    for veh, ws in ANS[seed].review.windows.items():
        if veh == demo.STORY_VEHICLE or len(ws) < 4:
            continue
        ys = [w.mpg for w in ws]
        m = sum(ys) / len(ys)
        cvs.append((sum((y - m) ** 2 for y in ys) / (len(ys) - 1)) ** 0.5 / m)
    assert min(cvs) > 0.015 and sorted(cvs)[len(cvs) // 2] > 0.025
