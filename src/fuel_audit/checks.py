"""Review patterns FA001 to FA010 on the rows that passed the data-quality checks.

Each check says what it saw in numbers. None of them says why it happened: an over-capacity fill
can be a second container for a mower, a close fill can be a top-off before a long trip, and a
far merchant can be a detour. The output is a list of patterns to review.

MPG between fills (FA003). A fill is read as filling the tank, so the gallons bought at a fill
replace what was burned since the fill before. The MPG at fill i is the telematics miles from
fill i - k to fill i divided by the gallons of fills i - k + 1 to i, with k = mpg_window_fills
(3 in the example). Using k fills instead of one means a partial fill inside the window cancels
out (the next full fill buys what it left). The telematics odometer at a fill is the start
reading of that day (or the end of the latest earlier day with a row), so the fill counts at the
start of its day. A window is skipped, and counted as skipped, when the vehicle has fewer than
k + 1 fills, when any of its fills is already FA001 or FA002 (so the same extra gallons are not
reported twice), when a row of that vehicle left the analysis for a data error inside it, or
when an odometer is unknown. Duplicate swipes (FA007) and fills on a vehicle not in service
(FA009) are not fills of that vehicle and stay out of the sequence.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from fuel_audit.geo import haversine
from fuel_audit.loader import Dataset
from fuel_audit.model import Finding, Txn
from fuel_audit.policy import DAY_NAMES, Policy
from fuel_audit.stats import median
from fuel_audit.timeparse import clock, minutes_between

COUNTS = ("odometer_missing", "odometer_no_telematics", "price_not_compared",
          "location_not_checkable", "close_not_checkable", "windows_scored", "windows_skipped")


@dataclass(frozen=True)
class Window:
    vehicle: str
    txn: str
    line: int
    day: date
    mpg: float
    miles: float
    gallons: float


@dataclass
class Review:
    findings: list[Finding]
    windows: dict[str, list[Window]]
    fills: dict[str, list[Txn]]
    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys(COUNTS, 0))


def _money(x: float) -> float:
    v = round(max(x, 0.0), 2)
    return 0.0 if v == 0 else v


def _ping_note(ds: Dataset, t: Txn) -> str:
    tel = ds.tel.get((t.vehicle, t.day))
    if tel is None:
        return "no telematics activity that day"
    inside = tel.first_ping <= t.stamp.minute_of_day <= tel.last_ping if t.stamp else False
    return (f"telematics active {clock(tel.first_ping)} to {clock(tel.last_ping)} that day, "
            f"{'inside' if inside else 'outside'} that span")


def review(ds: Dataset, policy: Policy) -> Review:
    blocked = ds.blocked
    txns = sorted((t for t in ds.txns if t.line not in blocked),
                  key=lambda t: (t.stamp.wall if t.stamp else None, t.line))
    found: list[Finding] = []
    counts = dict.fromkeys(COUNTS, 0)

    def add(rule: str, t: Txn, fld: str, text: str, savings: float = 0.0) -> None:
        found.append(Finding(rule, t.line, t.txn, t.vehicle, fld, text, _money(savings)))

    not_in_service: set[int] = set()
    for t in txns:
        v = ds.vehicles[t.vehicle]
        if not v.in_service_on(t.day):
            not_in_service.add(t.line)
            span = (f"{v.in_service or 'the start'} to {v.out_service or 'now'}")
            add("FA009", t, "vehicle", f"{v.vehicle} is in service {span}; card {t.card} was "
                f"used for it on {t.day}", t.amount or 0.0)

    # FA007: the later of two swipes on one card at one merchant for the same amount.
    dups: set[int] = set()
    by_card: dict[str, list[Txn]] = defaultdict(list)
    for t in txns:
        for p in by_card[t.card]:
            if (p.merchant == t.merchant and round(p.amount or 0, 2) == round(t.amount or 0, 2)
                    and p.line not in dups and t.stamp and p.stamp):
                gap = minutes_between(p.stamp, t.stamp)
                if 0 <= gap <= policy.duplicate_minutes:
                    dups.add(t.line)
                    add("FA007", t, "amount", f"same card, merchant {t.merchant} and amount "
                        f"{t.amount:.2f} as {p.txn} {gap:g} minutes earlier", t.amount or 0.0)
                    break
        by_card[t.card].append(t)

    for t in txns:
        assert t.stamp is not None
        wd, minute = t.stamp.wall.weekday(), t.stamp.minute_of_day
        if not policy.on_shift(wd, minute):
            add("FA004", t, "timestamp", f"{DAY_NAMES[wd]} {clock(minute)}, outside shift "
                f"{clock(policy.shift_start)} to {clock(policy.shift_end)} on working days; "
                + _ping_note(ds, t))

    # FA010: price against the other fills of the same grade, same day, within the area.
    by_day: dict[tuple[date, str], list[Txn]] = defaultdict(list)
    for t in txns:
        by_day[(t.day, t.grade)].append(t)
    for t in txns:
        assert t.lat is not None and t.lon is not None and t.unit_price is not None
        others = [o.unit_price for o in by_day[(t.day, t.grade)] if o is not t
                  and o.unit_price is not None and o.lat is not None and o.lon is not None
                  and haversine(t.lat, t.lon, o.lat, o.lon) <= policy.price_area_miles]
        if len(others) < policy.price_min_n:
            counts["price_not_compared"] += 1
            continue
        med = median(others)
        if t.unit_price > med * (1 + policy.price_above_median_pct / 100) + 1e-9:
            over = 100 * (t.unit_price / med - 1)
            add("FA010", t, "unit_price", f"{t.unit_price:.3f} a gallon of {t.grade}, "
                f"{over:.1f}% above the median {med:.3f} of {len(others)} other fills within "
                f"{policy.price_area_miles:g} miles that day",
                (t.unit_price - med) * (t.gallons or 0))

    grade_day: dict[tuple[date, str], list[float]] = defaultdict(list)
    for t in txns:
        grade_day[(t.day, t.grade)].append(t.unit_price or 0.0)
    for t in txns:
        if t.line in not_in_service:
            continue
        v = ds.vehicles[t.vehicle]
        g, price = t.gallons or 0.0, t.unit_price or 0.0
        if g > v.tank * (1 + policy.tank_tolerance_pct / 100) + 1e-9:
            add("FA001", t, "gallons", f"{g:g} gallons into a {v.tank:g} gallon tank "
                f"({policy.tank_tolerance_pct:g}% tolerance)", (g - v.tank) * price)
        if t.grade != v.grade:
            right = grade_day.get((t.day, v.grade))
            extra = (price - median(right)) * g if right else 0.0
            add("FA006", t, "grade", f"{t.grade} bought for a vehicle that takes {v.grade}",
                extra)
        assert t.lat is not None and t.lon is not None
        d_base = haversine(v.base_lat, v.base_lon, t.lat, t.lon)
        if d_base > policy.far_from_base_miles:
            tel = ds.tel.get((t.vehicle, t.day))
            if tel is None or tel.box is None:
                counts["location_not_checkable"] += 1
            else:
                d_box = tel.box.distance(t.lat, t.lon)
                if d_box > policy.route_margin_miles:
                    add("FA005", t, "merchant", f"merchant {t.merchant} is {d_base:.1f} miles "
                        f"from base and {d_box:.1f} miles outside that day's route box")

    fills: dict[str, list[Txn]] = defaultdict(list)
    for t in txns:
        if t.line not in not_in_service and t.line not in dups:
            fills[t.vehicle].append(t)

    tol = policy.odometer_tolerance_miles
    for veh, seq in fills.items():
        last_good: float | None = None
        for t in seq:
            if t.odometer is None:
                counts["odometer_missing"] += 1
                continue
            reasons = []
            tel = ds.tel.get((veh, t.day))
            if tel is None:
                counts["odometer_no_telematics"] += 1
            elif not tel.start - tol <= t.odometer <= tel.end + tol:
                reasons.append(f"entered {t.odometer:g} but telematics read {tel.start:g} to "
                               f"{tel.end:g} that day")
            if last_good is not None and t.odometer < last_good:
                reasons.append(f"entered {t.odometer:g}, below the previous entry {last_good:g}")
            if reasons:
                add("FA008", t, "odometer", "; ".join(reasons))
            else:
                last_good = t.odometer

    for veh, seq in fills.items():
        v = ds.vehicles[veh]
        for prev, cur in zip(seq, seq[1:], strict=False):
            a = ds.odometer_at_start(veh, prev.day)
            b = ds.odometer_at_start(veh, cur.day)
            if a is None or b is None:
                counts["close_not_checkable"] += 1
                continue
            miles, g = b - a, cur.gallons or 0.0
            if miles < policy.close_fill_miles and g > policy.close_fill_gallons:
                burn = miles / v.mpg_min
                add("FA002", cur, "gallons", f"{g:g} gallons {miles:g} telematics miles after "
                    f"fill {prev.txn} on {prev.day}; at {v.mpg_min:g} MPG those miles burn "
                    f"{burn:.1f} gallons", (g - burn) * (cur.unit_price or 0))

    extra = {f.line for f in found if f.rule in ("FA001", "FA002")}
    left_out: dict[str, list[Txn]] = defaultdict(list)
    for t in ds.txns:
        if t.line in blocked and t.stamp and t.vehicle in ds.vehicles:
            left_out[t.vehicle].append(t)
    k = policy.mpg_window_fills
    windows: dict[str, list[Window]] = {}
    for veh, seq in sorted(fills.items()):
        v = ds.vehicles[veh]
        out: list[Window] = []
        for i in range(k, len(seq)):
            a, b = seq[i - k], seq[i]
            part = seq[i - k + 1:i + 1]
            assert a.stamp and b.stamp
            oa, ob = ds.odometer_at_start(veh, a.day), ds.odometer_at_start(veh, b.day)
            gallons = sum(f.gallons or 0.0 for f in part)
            if (any(f.line in extra for f in part) or oa is None or ob is None
                    or any(a.stamp.wall < x.stamp.wall <= b.stamp.wall
                           for x in left_out[veh] if x.stamp)
                    or ob - oa <= 0 or gallons <= 0):
                counts["windows_skipped"] += 1
                continue
            counts["windows_scored"] += 1
            mpg = (ob - oa) / gallons
            out.append(Window(veh, b.txn, b.line, b.day, mpg, ob - oa, gallons))
            if not v.mpg_min <= mpg <= v.mpg_max:
                low = mpg < v.mpg_min
                op = ds.odometer_at_start(veh, seq[i - 1].day)
                own = (ob - op) if op is not None else 0.0
                save = ((b.gallons or 0) - own / v.mpg_min) * (b.unit_price or 0) if low else 0
                add("FA003", b, "gallons", f"{mpg:.1f} MPG over the {k} fills to this one "
                    f"({ob - oa:g} miles, {gallons:.1f} gallons); expected {v.mpg_min:g} to "
                    f"{v.mpg_max:g}", save)
        windows[veh] = out
    found.sort(key=lambda f: (f.line, f.rule))
    return Review(found, windows, dict(fills), counts)
