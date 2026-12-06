"""Read the transactions, vehicles and telematics CSVs and run the data-quality checks.

The vehicles and telematics files are reference data: anything wrong in them stops the run with
a line number. The transactions file is checked row by row; a row with a data-quality error
(DQ001 to DQ006) is listed and leaves the analysis, and every other row stays.
"""

from __future__ import annotations

import bisect
import csv
import io
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from fuel_audit.geo import Box, valid_point
from fuel_audit.model import (
    GRADES,
    TEL_COLUMNS,
    VEHICLE_COLUMNS,
    Finding,
    TelDay,
    Txn,
    Vehicle,
)
from fuel_audit.policy import Policy
from fuel_audit.timeparse import ParseError, parse_clock, parse_date, parse_stamp

REQUIRED_COLUMNS = ("txn", "card", "vehicle", "driver", "timestamp", "merchant",
                    "merchant_lat", "merchant_lon", "grade", "gallons", "unit_price", "amount")
REQUIRED_TEL = TEL_COLUMNS[:6]
BOX_COLUMNS = TEL_COLUMNS[6:]


class InputError(ValueError):
    """A file cannot be read as the table it should be."""


@dataclass
class Dataset:
    txns: list[Txn]
    issues: list[Finding]
    vehicles: dict[str, Vehicle] = field(default_factory=dict)
    tel: dict[tuple[str, date], TelDay] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._days: dict[str, list[TelDay]] = {}
        for t in sorted(self.tel.values(), key=lambda t: (t.vehicle, t.day)):
            self._days.setdefault(t.vehicle, []).append(t)

    @property
    def blocked(self) -> set[int]:
        """Lines with a data-quality error: they leave the analysis."""
        return {i.line for i in self.issues}

    def tel_days(self, vehicle: str) -> list[TelDay]:
        return self._days.get(vehicle, [])

    def odometer_at_start(self, vehicle: str, day: date) -> float | None:
        """The telematics odometer when the day began: that day's start reading, or else the
        end reading of the latest earlier day with a row (no row means the vehicle was parked,
        or the unit missed only that day). None before the first row."""
        t = self.tel.get((vehicle, day))
        if t:
            return t.start
        days = self._days.get(vehicle, [])
        k = bisect.bisect_left([d.day for d in days], day)
        return days[k - 1].end if k else None


def _table(text: str, required: tuple[str, ...], what: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿"), newline=""))
    names = [n.strip().lower() for n in reader.fieldnames or []]
    missing = [c for c in required if c not in names]
    if missing:
        raise InputError(f"{what}: missing column(s): " + ", ".join(missing))
    reader.fieldnames = names
    return [{k: (v or "").strip() for k, v in r.items() if k is not None} for r in reader]


def _read(path: str | Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise InputError(f"cannot read {path}: {e}") from e


def _float(text: str) -> float:
    v = float(text.replace(",", "")) if text else float("nan")
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError(f"{text!r} is not a number")
    return v


def _ref_num(r: dict[str, str], key: str, where: str, positive: bool = False) -> float:
    try:
        v = _float(r.get(key, ""))
    except ValueError as e:
        raise InputError(f"{where}: {key} {r.get(key, '')!r} is not a number") from e
    if positive and v <= 0:
        raise InputError(f"{where}: {key} must be greater than zero")
    return v


def _ref_date(r: dict[str, str], key: str, where: str) -> date | None:
    if not r.get(key):
        return None
    try:
        return parse_date(r[key])
    except ParseError as e:
        raise InputError(f"{where}: {key}: {e}") from e


def parse_vehicles(text: str) -> dict[str, Vehicle]:
    out: dict[str, Vehicle] = {}
    for n, r in enumerate(_table(text, VEHICLE_COLUMNS[:9], "vehicles"), start=2):
        where = f"vehicles line {n}"
        v = r["vehicle"].upper()
        if not v:
            raise InputError(f"{where}: vehicle is blank")
        if v in out:
            raise InputError(f"{where}: vehicle {v} is listed twice")
        grade = r["fuel_grade"].lower()
        if grade not in GRADES:
            raise InputError(f"{where}: fuel_grade {r['fuel_grade']!r} is not one of "
                             + ", ".join(GRADES))
        lat, lon = _ref_num(r, "base_lat", where), _ref_num(r, "base_lon", where)
        if not valid_point(lat, lon):
            raise InputError(f"{where}: base_lat and base_lon are not a point on Earth")
        lo, hi = _ref_num(r, "mpg_min", where, True), _ref_num(r, "mpg_max", where, True)
        if lo >= hi:
            raise InputError(f"{where}: mpg_min must be below mpg_max")
        start, end = _ref_date(r, "in_service", where), _ref_date(r, "out_service", where)
        if start and end and end < start:
            raise InputError(f"{where}: out_service is before in_service")
        out[v] = Vehicle(v, r["type"] or "vehicle", r["department"] or "unassigned",
                         _ref_num(r, "tank_gallons", where, True), grade, lat, lon, lo, hi,
                         start, end)
    return out


def parse_telematics(text: str, vehicles: dict[str, Vehicle]) -> dict[tuple[str, date], TelDay]:
    out: dict[tuple[str, date], TelDay] = {}
    for n, r in enumerate(_table(text, REQUIRED_TEL, "telematics"), start=2):
        where = f"telematics line {n}"
        v = r["vehicle"].upper()
        if v not in vehicles:
            raise InputError(f"{where}: vehicle {r['vehicle']!r} is not in the vehicles file")
        day = _ref_date(r, "date", where)
        if day is None:
            raise InputError(f"{where}: date is blank")
        if (v, day) in out:
            raise InputError(f"{where}: {v} on {day} is listed twice")
        start, end = _ref_num(r, "start_odometer", where), _ref_num(r, "end_odometer", where)
        if start < 0 or end < start:
            raise InputError(f"{where}: end_odometer is below start_odometer")
        try:
            first, last = parse_clock(r["first_ping"]), parse_clock(r["last_ping"])
        except ParseError as e:
            raise InputError(f"{where}: {e}") from e
        if last < first:
            raise InputError(f"{where}: last_ping is before first_ping")
        cells = [r.get(c, "") for c in BOX_COLUMNS]
        box = None
        if any(cells):
            if not all(cells):
                raise InputError(f"{where}: a route box needs all of " + ", ".join(BOX_COLUMNS))
            a, b, c, d = (_ref_num(r, k, where) for k in BOX_COLUMNS)
            if a > c or b > d or not (valid_point(a, b) and valid_point(c, d)):
                raise InputError(f"{where}: the route box is not min below max on Earth")
            box = Box(a, b, c, d)
        out[(v, day)] = TelDay(v, day, start, end, first, last, box)
    return out


def _txn(n: int, r: dict[str, str], vehicles: dict[str, Vehicle], seen: set[str],
         policy: Policy) -> tuple[Txn, list[Finding]]:
    issues: list[Finding] = []
    tid, veh = r["txn"], r["vehicle"].upper()

    def flag(rule: str, fld: str, text: str) -> None:
        issues.append(Finding(rule, n, tid, veh, fld, text))

    stamp = None
    try:
        stamp = parse_stamp(r["timestamp"])
    except ParseError as e:
        flag("DQ001", "timestamp", str(e))
    if veh not in vehicles:
        flag("DQ002", "vehicle", f"vehicle {r['vehicle']!r} is not in the vehicles file")
    bad: list[str] = [k for k in ("txn", "card", "merchant") if not r[k]]
    nums: dict[str, float | None] = {}
    for k in ("merchant_lat", "merchant_lon", "gallons", "unit_price", "amount"):
        try:
            nums[k] = _float(r[k])
        except ValueError:
            nums[k] = None
            bad.append(k)
    odo = None
    if r.get("odometer"):
        try:
            odo = _float(r["odometer"])
            if odo < 0:
                raise ValueError("negative")
        except ValueError:
            odo = None
            bad.append("odometer")
    lat, lon = nums["merchant_lat"], nums["merchant_lon"]
    if lat is not None and lon is not None and not valid_point(lat, lon):
        bad.append("merchant_lat")
    grade = r["grade"].lower()
    if grade not in GRADES:
        bad.append("grade")
    price = nums["unit_price"]
    if price is not None and price <= 0:
        bad.append("unit_price")
    if bad:
        flag("DQ003", bad[0], "unreadable or blank: " + ", ".join(bad))
    gal, amount = nums["gallons"], nums["amount"]
    if gal is not None and gal <= 0:
        flag("DQ004", "gallons", f"gallons {r['gallons']} is not above zero (a reversal or "
             "credit belongs in its own feed)")
    elif (gal is not None and price is not None and amount is not None and price > 0
          and abs(amount - round(gal * price, 2)) > policy.amount_tolerance + 1e-9):
        flag("DQ005", "amount", f"amount {amount:.2f} but {gal:g} gallons at {price:g} is "
             f"{gal * price:.2f}")
    if tid and tid in seen:
        flag("DQ006", "txn", f"transaction id {tid} already appears on an earlier row")
    if tid:
        seen.add(tid)
    t = Txn(n, tid, r["card"], veh, r["driver"], stamp, r["merchant"], r.get("merchant_name", ""),
            lat, lon, grade, gal, price, amount, odo, r)
    return t, issues


def parse_txns(rows: list[dict[str, str]], policy: Policy, vehicles: dict[str, Vehicle],
               tel: dict[tuple[str, date], TelDay]) -> Dataset:
    txns: list[Txn] = []
    issues: list[Finding] = []
    seen: set[str] = set()
    for n, r in enumerate(rows, start=2):
        keys = [k for k in r if k is not None] + [c for c in REQUIRED_COLUMNS if c not in r]
        r = {k: (r.get(k) or "").strip() for k in keys}
        t, found = _txn(n, r, vehicles, seen, policy)
        txns.append(t)
        issues += found
    return Dataset(txns, issues, vehicles, tel)


def load_text(text: str, policy: Policy, vehicles_text: str, tel_text: str) -> Dataset:
    vehicles = parse_vehicles(vehicles_text)
    tel = parse_telematics(tel_text, vehicles)
    return parse_txns(_table(text, REQUIRED_COLUMNS, "transactions"), policy, vehicles, tel)


def load(path: str | Path, policy: Policy, vehicles: str | Path | None = None,
         telematics: str | Path | None = None) -> Dataset:
    folder = Path(path).parent
    return load_text(_read(path), policy, _read(vehicles or folder / "vehicles.csv"),
                     _read(telematics or folder / "telematics.csv"))
