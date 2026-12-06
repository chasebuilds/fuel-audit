"""Totals, the review queue, savings counted once, costs split by grade, MPG rows and the story."""

from dataclasses import replace
from datetime import timedelta

import pytest
from helpers import D0, POLICY, run, series, stamp, tel_csv, txn

from fuel_audit.analysis import rule_counts


def _week(veh="V1", day=D0):
    """Three patterns on two fills in one week for one vehicle."""
    return [txn(txn="A", vehicle=veh, when=stamp(day, "21:00"), gallons=30.0),
            txn(txn="B", vehicle=veh, when=stamp(day + timedelta(days=1)), grade="premium")]


def test_empty_input():
    an = run([])
    assert an.totals["rows"] == 0 and an.queue == [] and an.story is None and an.mpg == []
    assert an.totals["first_day"] is None and an.savings["total_once"] == 0


def test_totals_split_rows():
    an = run([txn(txn="A"), txn(txn="B", vehicle="V9"), txn(txn="C", gallons=30.0,
                                                          when=stamp(D0 + timedelta(days=1)))])
    t = an.totals
    assert (t["rows"], t["analyzed"], t["error_rows"], t["data_findings"]) == (3, 2, 1, 1)
    assert (t["review_findings"], t["review_txns"], t["vehicle_weeks"]) == (1, 1, 1)


def test_queue_ranks_distinct_patterns_first():
    rows = _week() + [txn(txn=f"X{i}", vehicle="V2", grade="diesel", gallons=45.0,
                          when=stamp(D0 + timedelta(days=i), "10:00")) for i in range(3)]
    q = run(rows).queue
    assert [(x["vehicle"], x["patterns"], x["findings"]) for x in q] == [("V1", 3, 3),
                                                                         ("V2", 1, 3)]
    assert q[0]["rank"] == 1 and q[0]["rules"] == ["FA001", "FA004", "FA006"]


def test_queue_splits_weeks():
    rows = [txn(txn="A", gallons=30.0), txn(txn="B", gallons=30.0,
                                             when=stamp(D0 + timedelta(days=7)))]
    q = run(rows).queue
    assert [x["week"] for x in q] == ["2026-W02", "2026-W03"]


def test_queue_ties_broken_by_savings_then_name():
    rows = [txn(txn="A", gallons=30.0), txn(txn="B", vehicle="V2", grade="diesel", gallons=50.0)]
    q = run(rows).queue
    assert [x["vehicle"] for x in q] == ["V2", "V1"]


def test_queue_lists_cards_and_txns():
    q = run(_week()).queue[0]
    assert q["cards"] == ["C1"] and q["txns"] == ["A", "B"] and q["department"] == "Field Service"


def test_savings_count_each_transaction_once():
    rows = [txn(txn="A", gallons=30.0, price=3.0, when=stamp(D0, "21:00"))]
    an = run(rows)
    assert an.savings["total_once"] == 12.0 and an.savings["txns"] == 1


def test_savings_overlap_shown_apart():
    rows = [txn(txn="A", when=stamp(D0, "09:00"), price=3.0, gallons=30.0),
            txn(txn="B", when=stamp(D0, "09:05"), price=3.0, gallons=30.0)]
    an = run(rows)
    by = an.savings["by_rule"]
    # B is both over capacity (12) and a duplicate (90): counted once at 90
    assert by["FA001"]["dollars"] == 24.0 and by["FA007"]["dollars"] == 90.0
    assert an.savings["total_once"] == 102.0 and an.savings["per_pattern_sum"] == 114.0


def test_costs_never_pool_grades():
    rows = [txn(txn="A", gallons=10.0, price=3.0),
            txn(txn="B", vehicle="V2", grade="diesel", gallons=20.0, price=3.5)]
    c = run(rows).costs
    dept = {r["key"]: r for r in c["department"]}
    assert dept["Field Service"]["gallons"] == {"regular": 10.0, "premium": 0.0, "diesel": 0.0}
    assert dept["Delivery"]["gallons"]["diesel"] == 20.0
    month = c["month"][0]
    assert month["dollars"] == 100.0 and month["gallons"]["regular"] == 10.0
    assert month["price"] == {"regular": 3.0, "diesel": 3.5}


def test_costs_by_vehicle_has_telematics_miles():
    v = {r["key"]: r for r in run([txn()]).costs["vehicle"]}
    assert v["V1"]["miles"] == 5600.0 and v["V1"]["txns"] == 1


def test_totals_gallons_by_grade():
    t = run([txn(gallons=10.0), txn(txn="B", vehicle="V2", grade="diesel", gallons=5.0,
                                    when=stamp(D0, "10:00"))]).totals
    assert t["gallons"] == {"regular": 10.0, "premium": 0.0, "diesel": 5.0}


def test_mpg_rows():
    an = run(series(9, mpg=17.0, every=1))
    m = an.mpg[0]
    assert (m["vehicle"], m["windows"], m["first"], m["last"], m["below"], m["above"]) == (
        "V1", 6, 17.0, 17.0, 0, 0)
    assert m["change_pct"] == 0 and len(m["points"]) == 6


def _story_rows():
    mpg = [17.0] * 4 + [16.5, 16, 15.5, 15, 14.5, 14, 13.5, 13, 12.5, 12, 11.5, 11]
    return series(16, mpg=mpg, every=1)


def test_story_vehicle_found():
    s = run(_story_rows()).story
    v = s["vehicle"]
    assert v["vehicle"] == "V1" and v["drop_pct"] > 15 and v["slope_per_week"] < 0
    assert v["below_since"] is not None and v["over_capacity"] == 0
    assert "MPG fell steadily" in s["text"] and s["card"] is None


def test_story_needs_enough_windows():
    pol = replace(POLICY, story_min_windows=50)
    assert run(_story_rows(), policy=pol).story is None


def test_story_needs_enough_drop():
    pol = replace(POLICY, story_min_drop_pct=60)
    assert run(_story_rows(), policy=pol).story is None


def test_card_story():
    rows = [txn(txn=f"A{i}", gallons=30.0, when=stamp(D0 + timedelta(days=2 * i)))
            for i in range(3)]
    s = run(rows).story
    assert s["vehicle"] is None and s["card"]["card"] == "C1" and s["card"]["fills"] == 3
    assert s["text"].startswith("Card C1 shows 3 fills over tank capacity")


def test_card_story_says_over_capacity_windows_are_not_scored():
    # The over-capacity fills are kept out of the MPG windows, so "MPG in range" cannot speak
    # for them; the text has to say so.
    rows = [txn(txn=f"A{i}", gallons=30.0, when=stamp(D0 + timedelta(days=2 * i)))
            for i in range(3)]
    assert "windows holding an over-capacity fill are not scored" in run(rows).story["text"]


def test_card_story_needs_repeats():
    rows = [txn(txn=f"A{i}", gallons=30.0, when=stamp(D0 + timedelta(days=2 * i)))
            for i in range(2)]
    assert run(rows).story is None


def test_both_stories_say_they_differ():
    rows = _story_rows() + [txn(txn=f"Z{i}", vehicle="V2", card="C2", grade="diesel",
                                gallons=45.0, when=stamp(D0 + timedelta(days=2 * i), "10:00"))
                            for i in range(3)]
    s = run(rows).story
    assert "Separately, card C2" in s["text"] and "different card and vehicle" in s["text"]


def test_cards_list_shared_and_flagged():
    rows = [txn(txn="A"), txn(txn="B", vehicle="V4", when=stamp(D0 + timedelta(days=14))),
            txn(txn="C", card="C2", vehicle="V2", grade="diesel", gallons=45.0,
                when=stamp(D0, "10:00"))]
    cards = {c["card"]: c for c in run(rows).cards}
    assert cards["C1"]["vehicles"] == ["V1", "V4"] and cards["C1"]["findings"] == 0
    assert cards["C2"]["rules"] == {"FA001": 1}


def test_rule_counts_cover_every_rule():
    c = rule_counts(run([txn(vehicle="V9")]))
    assert len(c) == 16 and c["DQ002"] == 1 and sum(c.values()) == 1


def test_weekdays_without_telematics():
    skip = {("V1", D0 + timedelta(days=1)), ("V1", D0 + timedelta(days=5))}
    an = run([txn()], tel_csv(skip=skip))
    # Jan 6 is a Tuesday (counted), Jan 10 a Saturday (not)
    assert an.counts["weekdays_without_telematics"] == 1


def test_routes_without_box_counted():
    assert run([txn()], tel_csv(box=False)).counts["routes_without_box"] == 4 * 56


@pytest.mark.parametrize("key", ["rows", "analyzed", "error_rows", "data_findings",
                                 "review_findings", "review_txns", "vehicle_weeks",
                                 "vehicles_in_queue", "multi_pattern_weeks", "vehicles", "cards",
                                 "dollars", "gallons", "telematics_miles", "telematics_days",
                                 "first_day", "last_day", "savings_once"])
def test_totals_keys(key):
    assert key in run([txn()]).totals
