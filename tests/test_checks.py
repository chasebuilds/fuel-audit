"""Review patterns FA001 to FA010: what fires each one, what does not, and the skip rules."""

from dataclasses import replace
from datetime import date, timedelta

import pytest
from helpers import D0, POLICY, odo, rules_of, run, series, stamp, tel_csv, txn, weekdays

from fuel_audit.checks import COUNTS, review


def fa(rows, tel=None, policy=POLICY):
    return [r for r in rules_of(rows, tel, policy) if r.startswith("FA")]


def finds(rows, rule, tel=None, policy=POLICY):
    return [f for f in run(rows, tel, policy).findings if f.rule == rule]


def test_clean_series_has_no_patterns():
    assert fa(series(10)) == []


@pytest.mark.parametrize("mpg", [14.0, 17.0, 20.0])
def test_clean_series_at_any_mpg_in_range(mpg):
    assert fa(series(10, mpg=mpg, every=1)) == []


# FA001 over tank capacity
@pytest.mark.parametrize("g,hit", [(26.0, False), (27.3, False), (27.31, True), (31.0, True),
                                   (12.0, False)])
def test_fa001_threshold(g, hit):
    assert (fa([txn(gallons=g)]) == ["FA001"]) is hit


def test_fa001_savings_is_extra_gallons_times_price():
    f = finds([txn(gallons=30.0, price=3.0)], "FA001")[0]
    assert f.savings == 12.0 and "26 gallon tank" in f.text


def test_fa001_tolerance_from_policy():
    strict = replace(POLICY, tank_tolerance_pct=0)
    assert fa([txn(gallons=26.5)], policy=strict) == ["FA001"]


def test_fa001_uses_each_vehicles_tank():
    assert fa([txn(vehicle="V2", grade="diesel", gallons=35.0)]) == []


# FA002 close fill
def test_fa002_second_fill_same_day():
    rows = [txn(txn="A"), txn(txn="B", when=stamp(D0, "13:00"), gallons=8.0)]
    f = finds(rows, "FA002")
    assert [x.txn for x in f] == ["B"] and "0 telematics miles" in f[0].text


def test_fa002_small_top_off_is_fine():
    rows = [txn(txn="A"), txn(txn="B", when=stamp(D0, "13:00"), gallons=4.0)]
    assert fa(rows) == []


def test_fa002_after_a_day_of_driving_is_fine():
    d1 = D0 + timedelta(days=1)
    rows = [txn(txn="A"), txn(txn="B", when=stamp(d1), gallons=8.0)]
    assert fa(rows) == []


def test_fa002_short_driving_day():
    d1 = D0 + timedelta(days=1)
    tel = tel_csv(miles=20.0)
    rows = [txn(txn="A"), txn(txn="B", when=stamp(d1), gallons=8.0)]
    assert fa(rows, tel) == ["FA002"]


def test_fa002_savings_uses_burnable_gallons():
    rows = [txn(txn="A"), txn(txn="B", when=stamp(D0, "13:00"), gallons=8.0, price=3.0)]
    assert finds(rows, "FA002")[0].savings == 24.0


def test_fa002_skips_duplicates():
    rows = [txn(txn="A"), txn(txn="B", when=stamp(D0, "09:04"))]
    assert fa(rows) == ["FA007"]


def test_fa002_not_checkable_without_telematics():
    tel = tel_csv(vehicles=("V2",))
    rows = [txn(txn="A"), txn(txn="B", when=stamp(D0, "13:00"), gallons=8.0)]
    an = run(rows, tel)
    assert an.counts["close_not_checkable"] == 1 and "FA002" not in [f.rule for f in an.findings]


def test_fa002_policy_thresholds():
    rows = [txn(txn="A"), txn(txn="B", when=stamp(D0, "13:00"), gallons=8.0)]
    assert fa(rows, policy=replace(POLICY, close_fill_gallons=9)) == []


# FA003 MPG between fills
def test_fa003_low_mpg():
    rows = series(8, mpg=11.0, every=1)
    f = finds(rows, "FA003")
    assert len(f) == 5 and "11.0 MPG" in f[0].text and "expected 13 to 21" in f[0].text


def test_fa003_high_mpg():
    rows = series(8, mpg=24.0, every=1)
    f = finds(rows, "FA003")
    assert len(f) == 5 and all(x.savings == 0 for x in f)


def test_fa003_low_mpg_has_savings():
    f = finds(series(8, mpg=11.0, every=1), "FA003")
    assert all(x.savings > 0 for x in f)


def test_fa003_needs_more_than_window_fills():
    assert fa(series(3, mpg=11.0, every=1)) == []
    assert run(series(3, mpg=11.0, every=1)).counts["windows_scored"] == 0


@pytest.mark.parametrize("k,expected", [(1, 6), (2, 5), (3, 4), (4, 3)])
def test_fa003_window_size(k, expected):
    pol = replace(POLICY, mpg_window_fills=k)
    assert run(series(7, mpg=11.0, every=1), policy=pol).counts["windows_scored"] == expected


def test_fa003_partial_fill_cancels_within_window():
    rows = series(8, mpg=17.0, every=1)
    # fill 4 buys 8 gallons short, fill 5 makes it up
    g4, g5 = float(rows[4]["gallons"]), float(rows[5]["gallons"])
    rows[4] = txn(txn="S4", when=rows[4]["timestamp"], gallons=round(g4 - 4, 3))
    rows[5] = txn(txn="S5", when=rows[5]["timestamp"], gallons=round(g5 + 4, 3))
    an = run(rows)
    w = {x.txn: x.mpg for x in an.review.windows["V1"]}
    # windows that hold both the short fill and the make-up fill read true
    assert abs(w["S5"] - 17.0) < 0.01 and abs(w["S6"] - 17.0) < 0.01
    # the window that starts at the short fill holds only the make-up, so it reads low
    assert w["S7"] < 17.0


def test_fa003_window_with_over_capacity_is_skipped():
    rows = series(8, mpg=17.0, every=1)
    rows[5] = txn(txn="S5", when=rows[5]["timestamp"], gallons=30.0)
    an = run(rows)
    assert [f.rule for f in an.findings] == ["FA001"]
    assert an.counts["windows_skipped"] == 3


def test_fa003_window_with_data_error_inside_is_skipped():
    rows = series(8, mpg=17.0, every=1)
    rows.insert(5, txn(txn="BAD", when=stamp(weekdays(5)[4], "10:00"), gallons=-3.0))
    an = run(rows)
    assert an.counts["windows_skipped"] == 3 and an.counts["windows_scored"] == 2


def test_fa003_story_trend_values():
    rows = series(10, mpg=[17, 17, 17, 16, 15, 14, 13, 12, 11, 10], every=1)
    an = run(rows)
    m = an.mpg[0]
    assert m["vehicle"] == "V1" and m["slope_per_week"] < 0 and m["below"] >= 2


def test_windows_use_telematics_not_entered_odometer():
    rows = series(6, mpg=17.0, every=1)
    for r in rows:
        r["odometer"] = "1"
    an = run(rows)
    assert all(abs(w.mpg - 17) < 0.01 for w in an.review.windows["V1"])


# FA004 shift hours
@pytest.mark.parametrize("hm,hit", [("05:59", True), ("06:00", False), ("12:00", False),
                                    ("18:59", False), ("19:00", True), ("23:30", True),
                                    ("00:10", True)])
def test_fa004_shift_edges(hm, hit):
    assert (fa([txn(when=stamp(D0, hm))]) == ["FA004"]) is hit


@pytest.mark.parametrize("offset,hit", [(5, True), (6, True), (4, False), (0, False)])
def test_fa004_weekend(offset, hit):
    d = D0 + timedelta(days=offset)
    assert (fa([txn(when=stamp(d, "10:00"))]) == ["FA004"]) is hit


def test_fa004_uses_wall_clock_not_utc():
    assert fa([txn(when="2026-01-05T09:00:00Z")]) == []


def test_fa004_policy_weekend_days():
    pol = replace(POLICY, weekend_days=(4,))
    assert fa([txn(when=stamp(D0 + timedelta(days=4), "10:00"))], policy=pol) == ["FA004"]
    assert fa([txn(when=stamp(D0 + timedelta(days=5), "10:00"))], policy=pol) == []


def test_fa004_text_names_ping_span():
    f = finds([txn(when=stamp(D0, "21:00"))], "FA004")[0]
    assert "Mon 21:00" in f.text and "06:00 to 18:00" in f.text and "outside that span" in f.text


def test_fa004_text_without_telematics():
    f = finds([txn(when=stamp(D0, "21:00"))], "FA004", tel=tel_csv(vehicles=("V2",)))[0]
    assert "no telematics activity" in f.text


# FA005 far merchant
def test_fa005_far_from_base_and_route():
    f = finds([txn(lat=38.2, lon=-96.2)], "FA005")
    assert len(f) == 1 and "miles from base" in f[0].text


def test_fa005_far_but_inside_route_box():
    tel = tel_csv().replace("37.2,-96.4,37.6,-96.0", "37.2,-96.4,38.3,-96.0")
    assert fa([txn(lat=38.2, lon=-96.2)], tel) == []


def test_fa005_far_but_within_margin_of_box():
    # 0.1 degrees north of the box edge is about 6.9 miles, inside the 10 mile margin
    assert fa([txn(lat=37.7, lon=-96.2)], tel_csv(start=10000.0).replace(
        "37.2,-96.4,37.6,-96.0", "37.2,-96.4,37.6,-96.0")) == []


def test_fa005_near_base_never_checked():
    assert fa([txn(lat=37.5, lon=-96.1)]) == []


def test_fa005_no_box_is_not_checkable():
    an = run([txn(lat=38.2, lon=-96.2)], tel_csv(box=False))
    assert an.counts["location_not_checkable"] == 1 and not an.findings


def test_fa005_threshold_from_policy():
    pol = replace(POLICY, far_from_base_miles=100)
    assert fa([txn(lat=38.2, lon=-96.2)], policy=pol) == []


# FA006 wrong grade
@pytest.mark.parametrize("veh,grade,hit", [("V1", "premium", True), ("V1", "diesel", True),
                                           ("V2", "regular", True), ("V2", "diesel", False),
                                           ("V1", "regular", False)])
def test_fa006_grade(veh, grade, hit):
    assert ("FA006" in fa([txn(vehicle=veh, grade=grade)])) is hit


def test_fa006_savings_is_price_difference():
    rows = [txn(txn="A", grade="premium", price=3.7, gallons=10.0),
            txn(txn="B", vehicle="V4", when=stamp(D0 + timedelta(days=14)), price=3.1)]
    rows.append(txn(txn="C", vehicle="V2", grade="diesel", price=3.6, when=stamp(D0, "10:00")))
    rows.append(txn(txn="D", vehicle="V3", price=3.1, when=stamp(D0, "11:00")))
    f = finds(rows, "FA006")[0]
    assert f.savings == 6.0


# FA007 duplicate swipe
def test_fa007_same_swipe_minutes_later():
    rows = [txn(txn="A"), txn(txn="B", when=stamp(D0, "09:06"))]
    f = finds(rows, "FA007")
    assert [x.txn for x in f] == ["B"] and "6 minutes" in f[0].text and f[0].savings == 37.2


@pytest.mark.parametrize("over", [{"merchant": "M2"}, {"amount": "37.21"}, {"card": "C2"}])
def test_fa007_needs_same_card_merchant_amount(over):
    b = txn(txn="B", when=stamp(D0, "09:06"))
    b.update(over)
    if "amount" in over:
        b["gallons"] = "12.003"
        b["amount"] = "37.21"
    assert "FA007" not in fa([txn(txn="A"), b])


def test_fa007_outside_window():
    assert "FA007" not in fa([txn(txn="A"), txn(txn="B", when=stamp(D0, "09:11"))])


def test_fa007_across_daylight_saving_uses_offsets():
    d = date(2026, 3, 8)
    rows = [txn(txn="A", when=f"{d}T01:58:00-06:00"), txn(txn="B", when=f"{d}T03:01:00-05:00")]
    f = finds(rows, "FA007")
    assert len(f) == 1 and "3 minutes" in f[0].text


def test_fa007_three_swipes_two_findings():
    rows = [txn(txn="A"), txn(txn="B", when=stamp(D0, "09:03")),
            txn(txn="C", when=stamp(D0, "09:06"))]
    assert [x.txn for x in finds(rows, "FA007")] == ["B", "C"]


def test_fa007_shared_card_two_vehicles():
    rows = [txn(txn="A"), txn(txn="B", vehicle="V4", when=stamp(D0 + timedelta(days=14)))]
    assert "FA007" not in fa(rows)


# FA008 odometer
def test_fa008_entry_matches_telematics():
    assert fa([txn(odometer="10050")]) == []


@pytest.mark.parametrize("entered,hit", [("9975", False), ("9974", True), ("10125", False),
                                         ("10126", True), ("11050", True)])
def test_fa008_tolerance(entered, hit):
    assert ("FA008" in fa([txn(odometer=entered)])) is hit


def test_fa008_backwards():
    d1 = D0 + timedelta(days=2)
    tel = tel_csv(skip={("V1", d1)})
    rows = [txn(txn="A", odometer="10050"), txn(txn="B", when=stamp(d1), odometer="9900",
                                                gallons=15.0)]
    f = finds(rows, "FA008", tel)
    assert len(f) == 1 and "below the previous entry 10050" in f[0].text


def test_fa008_flagged_entry_is_not_the_reference():
    d1, d2 = D0 + timedelta(days=1), D0 + timedelta(days=2)
    rows = [txn(txn="A", odometer="10050"), txn(txn="B", when=stamp(d1), odometer="19999"),
            txn(txn="C", when=stamp(d2), odometer="10250")]
    assert [f.txn for f in finds(rows, "FA008")] == ["B"]


def test_fa008_missing_entry_counted():
    an = run([txn(odometer="")])
    assert an.counts["odometer_missing"] == 1


def test_fa008_no_telematics_counted():
    an = run([txn(odometer="5")], tel_csv(vehicles=("V2",)))
    assert an.counts["odometer_no_telematics"] == 1 and not an.findings


# FA009 not in service
def test_fa009_after_out_service():
    d = date(2026, 1, 19)
    f = finds([txn(vehicle="V3", when=stamp(d))], "FA009")
    assert len(f) == 1 and "to 2026-01-16" in f[0].text and f[0].savings == 37.2


def test_fa009_before_in_service():
    assert fa([txn(vehicle="V4", when=stamp(D0))]) == ["FA009"]


def test_fa009_on_last_day_is_fine():
    assert fa([txn(vehicle="V3", when=stamp(date(2026, 1, 16)))]) == []


def test_fa009_skips_vehicle_checks():
    rows = [txn(vehicle="V3", when=stamp(date(2026, 1, 19)), gallons=40.0, grade="diesel")]
    assert fa(rows) == ["FA009"]


# FA010 price
def _area(price, n=3, grade="regular", **kw):
    others = [txn(txn=f"O{i}", vehicle="V2" if grade == "diesel" else "V4", card=f"C{i + 5}",
                  when=stamp(date(2026, 1, 20), f"1{i}:00"), price=3.0, grade=grade)
              for i in range(n)]
    return others + [txn(txn="X", vehicle="V1", when=stamp(date(2026, 1, 20), "09:00"),
                         price=price, grade=grade, **kw)]


@pytest.mark.parametrize("price,hit", [(3.36, False), (3.361, True), (3.9, True), (2.5, False)])
def test_fa010_threshold(price, hit):
    assert ("FA010" in fa(_area(price))) is hit


def test_fa010_needs_enough_neighbours():
    an = run(_area(3.9, n=2))
    assert "FA010" not in [f.rule for f in an.findings]
    assert an.counts["price_not_compared"] == 3


def test_fa010_far_neighbours_do_not_count():
    rows = _area(3.9)
    for r in rows[:3]:
        r["merchant_lat"] = "38.4"
    assert "FA010" not in fa(rows)


def test_fa010_compares_same_grade_only():
    rows = _area(3.9, grade="regular")
    for r in rows[:3]:
        r["grade"] = "premium"
    assert "FA010" not in fa(rows)


def test_fa010_savings_and_text():
    f = finds(_area(3.6, gallons=10.0), "FA010")[0]
    assert f.savings == 6.0 and "20.0% above the median 3.000 of 3 other fills" in f.text


def test_fa010_policy_percent():
    assert "FA010" not in fa(_area(3.6), policy=replace(POLICY, price_above_median_pct=25))


# General
def test_counts_keys():
    assert set(run([txn()]).counts) >= set(COUNTS)


def test_findings_sorted_by_line_then_rule():
    rows = [txn(txn="A", when=stamp(D0 + timedelta(days=5), "22:00"), gallons=30.0)]
    assert [f.rule for f in run(rows).findings] == ["FA001", "FA004"]


def test_blocked_rows_never_reviewed():
    assert rules_of([txn(gallons=30.0, amount="1.00")]) == ["DQ005"]


def test_review_returns_fill_sequences():
    from helpers import ds

    rv = review(ds(series(5)), POLICY)
    assert [t.txn for t in rv.fills["V1"]] == ["S0", "S1", "S2", "S3", "S4"]


def test_odometer_helper_matches_tel():
    assert odo(D0 + timedelta(days=3)) == 10300
