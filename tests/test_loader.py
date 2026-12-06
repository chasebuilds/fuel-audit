"""Data-quality rules DQ001 to DQ006, and the reference files that stop a run when wrong."""

import pytest
from helpers import POLICY, TEL_HEAD, VEHICLES, VEHICLES_CSV, ds, rules_of, tel_csv, txn

from fuel_audit.loader import (
    REQUIRED_COLUMNS,
    InputError,
    load,
    load_text,
    parse_telematics,
    parse_vehicles,
)
from fuel_audit.model import TXN_COLUMNS
from fuel_audit.rules import DATA_RULES, REVIEW_RULES, RULES


def dq(rows):
    return [i.rule for i in ds(rows).issues]


def test_clean_row_has_no_findings():
    assert rules_of([txn()]) == []


def test_rule_ids_in_order():
    assert list(RULES) == [f"DQ{n:03d}" for n in range(1, 7)] + [f"FA{n:03d}" for n in
                                                                  range(1, 11)]


def test_data_and_review_split():
    assert DATA_RULES == tuple(f"DQ{n:03d}" for n in range(1, 7))
    assert REVIEW_RULES == tuple(f"FA{n:03d}" for n in range(1, 11))
    assert {RULES[r].severity for r in DATA_RULES} == {"error"}
    assert {RULES[r].severity for r in REVIEW_RULES} == {"review"}


@pytest.mark.parametrize("bad", ["", "2026-02-30T10:00:00", "2026-13-01T10:00", "02/14/2026 10:15",
                                 "2026-01-05", "2026-01-05T25:00", "2026-01-05T10:00+15:00",
                                 "yesterday", "2026-01-05T10:00:00-0600"])
def test_dq001_unreadable_timestamp(bad):
    assert dq([txn(when=bad)]) == ["DQ001"] if bad else dq([txn(timestamp="")]) == ["DQ001"]


@pytest.mark.parametrize("good", ["2026-01-05T10:00", "2026-01-05 10:00:30",
                                  "2026-01-05T10:00:00Z", "2026-01-05T10:00:00+01:00",
                                  "2026-01-05T10:00:00-05:00"])
def test_dq001_readable_forms(good):
    assert dq([txn(when=good)]) == []


@pytest.mark.parametrize("veh", ["V9", "", "X1", "V01"])
def test_dq002_unknown_vehicle(veh):
    assert dq([txn(vehicle=veh)]) == ["DQ002"]


def test_vehicle_ids_are_case_insensitive():
    assert dq([txn(vehicle="v1")]) == []


@pytest.mark.parametrize("field,value", [
    ("gallons", "12.4O"), ("gallons", ""), ("unit_price", "n/a"), ("unit_price", "0"),
    ("unit_price", "-3.1"), ("amount", "abc"), ("merchant_lat", "north"),
    ("merchant_lat", "95"), ("merchant_lon", ""), ("odometer", "12x"), ("odometer", "-5"),
    ("grade", "e85"), ("grade", ""), ("txn", ""), ("card", ""), ("merchant", ""),
    ("gallons", "nan"), ("amount", "inf")])
def test_dq003_unreadable_value(field, value):
    row = txn()
    row[field] = value
    assert dq([row]) == ["DQ003"]


def test_dq003_lists_every_bad_field_once():
    row = txn(gallons="x", price="y", amount="1.00")
    issues = ds([row]).issues
    assert [i.rule for i in issues] == ["DQ003"] and "gallons, unit_price" in issues[0].text


def test_thousands_separator_reads():
    assert dq([txn(odometer="12,345")]) == []


@pytest.mark.parametrize("g", [0.0, -12.5, -0.001])
def test_dq004_gallons_not_positive(g):
    assert dq([txn(gallons=g)]) == ["DQ004"]


def test_dq004_skips_amount_check():
    assert dq([txn(gallons=-10.0, amount="5.00")]) == ["DQ004"]


@pytest.mark.parametrize("delta", [0.03, -0.03, 1.0, 12.5, -40.0])
def test_dq005_amount_mismatch(delta):
    assert dq([txn(gallons=10.0, price=3.1, amount=f"{31.0 + delta:.2f}")]) == ["DQ005"]


@pytest.mark.parametrize("delta", [0.0, 0.01, -0.02, 0.02])
def test_dq005_rounding_is_allowed(delta):
    assert dq([txn(gallons=10.0, price=3.1, amount=f"{31.0 + delta:.2f}")]) == []


def test_dq005_tolerance_from_policy():
    from dataclasses import replace

    loose = replace(POLICY, amount_tolerance=5.0)
    rows = [txn(gallons=10.0, price=3.1, amount="34.00")]
    assert [i.rule for i in ds(rows, policy=loose).issues] == []


def test_dq006_duplicate_id_flags_later_row():
    issues = ds([txn(), txn(when="2026-01-06T09:00:00-06:00")]).issues
    assert [(i.rule, i.line) for i in issues] == [("DQ006", 3)]


def test_dq006_three_copies_two_findings():
    assert dq([txn(), txn(), txn()]) == ["DQ006", "DQ006"]


def test_distinct_ids_fine():
    assert dq([txn(txn="A"), txn(txn="B", when="2026-01-06T09:00:00-06:00")]) == []


def test_errors_leave_the_analysis():
    from helpers import run

    an = run([txn(txn="A"), txn(txn="B", vehicle="V9")])
    assert an.totals["analyzed"] == 1 and an.totals["error_rows"] == 1


def test_one_row_can_have_two_data_errors():
    assert sorted(dq([txn(vehicle="V9", when="bad")])) == ["DQ001", "DQ002"]


def test_finding_carries_line_and_field():
    i = ds([txn(), txn(txn="T2", gallons=-1.0)]).issues[0]
    assert (i.line, i.field, i.txn, i.severity) == (3, "gallons", "T2", "error")


def test_bom_and_case_in_headers():
    head = ",".join(c.upper() for c in TXN_COLUMNS)
    row = txn()
    text = "﻿" + head + "\n" + ",".join(row[c] for c in TXN_COLUMNS) + "\n"
    d = load_text(text, POLICY, VEHICLES_CSV, tel_csv())
    assert len(d.txns) == 1 and not d.issues


@pytest.mark.parametrize("col", REQUIRED_COLUMNS)
def test_missing_required_column(col):
    cols = [c for c in TXN_COLUMNS if c != col]
    with pytest.raises(InputError, match="missing column"):
        load_text(",".join(cols) + "\n", POLICY, VEHICLES_CSV, tel_csv())


@pytest.mark.parametrize("col", ["merchant_name", "odometer"])
def test_optional_columns(col):
    cols = [c for c in TXN_COLUMNS if c != col]
    row = txn()
    text = ",".join(cols) + "\n" + ",".join(row[c] for c in cols) + "\n"
    d = load_text(text, POLICY, VEHICLES_CSV, tel_csv())
    assert not d.issues and d.txns[0].odometer is None


def test_load_reads_neighbour_files(tmp_path):
    (tmp_path / "vehicles.csv").write_text(VEHICLES_CSV, encoding="utf-8")
    (tmp_path / "telematics.csv").write_text(tel_csv(), encoding="utf-8")
    f = tmp_path / "transactions.csv"
    row = txn()
    f.write_text(",".join(TXN_COLUMNS) + "\n" + ",".join(row[c] for c in TXN_COLUMNS) + "\n",
                 encoding="utf-8")
    assert len(load(f, POLICY).txns) == 1


def test_load_missing_file(tmp_path):
    with pytest.raises(InputError, match="cannot read"):
        load(tmp_path / "nope.csv", POLICY)


# Vehicles file
def _veh(line):
    return VEHICLES_CSV.splitlines()[0] + "\n" + line + "\n"


@pytest.mark.parametrize("line,msg", [
    (",pickup,X,26,regular,37,-96,13,21,,", "blank"),
    ("V1,pickup,X,26,kerosene,37,-96,13,21,,", "fuel_grade"),
    ("V1,pickup,X,0,regular,37,-96,13,21,,", "greater than zero"),
    ("V1,pickup,X,abc,regular,37,-96,13,21,,", "not a number"),
    ("V1,pickup,X,26,regular,99,-96,13,21,,", "point on Earth"),
    ("V1,pickup,X,26,regular,37,-96,21,13,,", "mpg_min"),
    ("V1,pickup,X,26,regular,37,-96,13,13,,", "mpg_min"),
    ("V1,pickup,X,26,regular,37,-96,13,21,2026-02-01,2026-01-01", "before"),
    ("V1,pickup,X,26,regular,37,-96,13,21,2026-02-30,", "real date"),
])
def test_bad_vehicles(line, msg):
    with pytest.raises(InputError, match=msg):
        parse_vehicles(_veh(line))


def test_vehicle_listed_twice():
    with pytest.raises(InputError, match="twice"):
        parse_vehicles(VEHICLES_CSV + "V1,pickup,X,26,regular,37,-96,13,21,,\n")


def test_vehicles_parse():
    v = VEHICLES["V3"]
    assert (v.tank, v.grade, v.mpg_min, v.mpg_max, str(v.out_service)) == (
        14.0, "regular", 26.0, 38.0, "2026-01-16")
    assert VEHICLES["V1"].in_service is None


def test_vehicles_missing_column():
    with pytest.raises(InputError, match="missing column"):
        parse_vehicles("vehicle,type\nV1,pickup\n")


# Telematics file
@pytest.mark.parametrize("line,msg", [
    ("V9,2026-01-05,1,2,06:00,18:00,,,,", "not in the vehicles"),
    ("V1,,1,2,06:00,18:00,,,,", "blank"),
    ("V1,2026-01-05,5,2,06:00,18:00,,,,", "below"),
    ("V1,2026-01-05,x,2,06:00,18:00,,,,", "not a number"),
    ("V1,2026-01-05,1,2,6am,18:00,,,,", "HH:MM"),
    ("V1,2026-01-05,1,2,18:00,06:00,,,,", "before first_ping"),
    ("V1,2026-01-05,1,2,06:00,18:00,37,-96,,", "needs all"),
    ("V1,2026-01-05,1,2,06:00,18:00,38,-96,37,-95", "min below max"),
    ("V1,2026-01-05,1,2,06:00,24:30,,,,", "clock"),
])
def test_bad_telematics(line, msg):
    with pytest.raises(InputError, match=msg):
        parse_telematics(TEL_HEAD + line + "\n", VEHICLES)


def test_telematics_twice():
    line = "V1,2026-01-05,1,2,06:00,18:00,,,,\n"
    with pytest.raises(InputError, match="twice"):
        parse_telematics(TEL_HEAD + line + line, VEHICLES)


def test_telematics_box_optional():
    t = parse_telematics(TEL_HEAD + "V1,2026-01-05,1,2,06:00,18:00,,,,\n", VEHICLES)
    assert next(iter(t.values())).box is None


def test_telematics_without_box_columns():
    t = parse_telematics("vehicle,date,start_odometer,end_odometer,first_ping,last_ping\n"
                         "V1,2026-01-05,1,2,06:00,18:00\n", VEHICLES)
    assert len(t) == 1


def test_odometer_at_start_uses_day_or_latest_earlier_end():
    from datetime import date

    from helpers import D0

    skip = {("V1", date(2026, 1, 7)), ("V1", date(2026, 1, 8))}
    d = ds([txn()], tel=tel_csv(skip=skip))
    assert d.odometer_at_start("V1", D0) == 10000
    assert d.odometer_at_start("V1", date(2026, 1, 7)) == 10200
    assert d.odometer_at_start("V1", date(2026, 1, 8)) == 10200
    assert d.odometer_at_start("V1", date(2026, 1, 9)) == 10400
    assert d.odometer_at_start("V1", date(2026, 1, 1)) is None
    assert d.odometer_at_start("V9", D0) is None
