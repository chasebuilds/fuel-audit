"""Seeded generator for the synthetic demo: a fleet, its telematics, card fills and planted faults.

Everything comes from one random.Random(seed) and fixed dates, so the output is the same on
every machine. The company, yards, merchants, vehicles, cards and drivers are invented
("Synthetic Fleet Co. (fictional)"); merchant names are made up and the coordinates are
synthetic points with no address behind them.

The fleet is simulated day by day: each working day a vehicle drives, burns fuel at its own MPG
and fills up when the tank runs low, mostly to full and sometimes partly. Noise that should not
be flagged is built in: partial fills, missed odometer entries, odometer typing slips of a few
miles, one-day telematics gaps, MPG that moves day to day and runs a few percent lower in January,
fills made part way through the day, pumps that click off a little short of full, vehicles that
report no route box, the daylight saving change on
2026-03-08 (the card export's UTC offset moves from -06:00 to -05:00), two vehicles sharing one
card, long-route trucks that fill far from base inside their route, a vehicle that enters
service late and one that leaves early, and prices that move by day and differ by area.

Two stories are planted for the code to find (nothing in the analysis names them): vehicle V07's
MPG falls steadily over the quarter while its fills stay normal size, and card C09 buys more than
the tank holds again and again on vehicle V09, whose MPG stays in range. On top of that each rule
is planted an exact number of times (PLANTED) on rows that are otherwise clean.
"""

from __future__ import annotations

import csv
import io
import random
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from functools import cache
from pathlib import Path

from fuel_audit.geo import haversine
from fuel_audit.model import TEL_COLUMNS, TXN_COLUMNS, VEHICLE_COLUMNS
from fuel_audit.policy import POLICY_TOML
from fuel_audit.timeparse import Stamp, clock, fmt_stamp

SEED = 20260105
START = date(2026, 1, 5)
DAYS = 91
DST_DAY = date(2026, 3, 8)
STORY_VEHICLE = "V07"
CARD_STORY = "C09"
CARD_VEHICLE = "V09"
CLUSTER_VEHICLE = "V15"
SHARED_CARD = ("C30", ("V30", "V31"))
LATE_VEHICLE, LATE_START = "V35", date(2026, 2, 2)
RETIRED_VEHICLE, RETIRED_END = "V36", date(2026, 3, 13)
NO_BOX = ("V20", "V21", "V22")
COMPANY = "Synthetic Fleet Co. (fictional)"
# Noise that keeps MPG between fills from looking like a formula: day-to-day MPG (traffic,
# idling, load), how far short of the brim the pump clicks off, and a winter loss that fades.
DAY_MPG_SD = 0.06
CLICK_OFF = 0.05
WINTER_LOSS = 0.06

# Rule id to how many times the demo plants it. FA003 is the story vehicle's low MPG windows.
PLANTED = {"DQ001": 2, "DQ002": 2, "DQ003": 2, "DQ004": 2, "DQ005": 2, "DQ006": 2,
           "FA001": 6, "FA002": 3, "FA003": 7, "FA004": 4, "FA005": 3, "FA006": 3,
           "FA007": 3, "FA008": 3, "FA009": 2, "FA010": 3}

MI_LAT = 69.0
MI_LON = 54.9  # miles per degree of longitude near the synthetic latitude
YARDS = {"north": (37.95, -96.20), "central": (37.40, -96.20), "south": (36.85, -96.20)}
HIGHWAY = (37.40, -94.90)
REGION_PRICE = {"north": 0.0, "central": 0.06, "south": -0.05, "highway": 0.12}
GRADE_PRICE = {"regular": 0.0, "premium": 0.62, "diesel": 0.48}
RING = ((3, 2), (-5, 4), (8, -3), (-2, -9), (10, 6), (-9, -4))
WORDS = ("Cottonwood", "Redbud", "Bluestem", "Meadowlark", "Kestrel", "Sandhill", "Willow",
         "Juniper", "Flint Hill", "Larkspur", "Thistle", "Prairie Rose", "Osage", "Coyote Creek",
         "Sunflower", "Big Sky", "Quail Run", "Mulberry", "Long Haul", "Mile Marker", "Crossroads")
KINDS = ("Fuel Stop", "Corner Fuel", "Fuel Depot")

SPECS = {  # type: tank, grade, mpg_min, mpg_max, daily miles low, high
    "sedan": (14.0, "regular", 26.0, 38.0, 60, 110),
    "pickup": (26.0, "regular", 13.0, 21.0, 50, 120),
    "cargo van": (25.0, "regular", 13.0, 21.0, 70, 130),
    "box truck": (40.0, "diesel", 7.0, 12.0, 90, 160),
}
TYPE_CYCLE = ("pickup", "cargo van", "sedan", "pickup", "box truck", "cargo van")
DEPARTMENTS = ("Field Service", "Facilities", "Delivery", "Grounds")


@dataclass(frozen=True)
class Merchant:
    id: str
    name: str
    region: str
    lat: float
    lon: float
    offset: float


def _merchants() -> tuple[Merchant, ...]:
    out = []
    n = 0
    for region, (lat, lon) in (*YARDS.items(), ("highway", HIGHWAY)):
        ring = RING if region != "highway" else RING[:3]
        for dx, dy in ring:
            n += 1
            out.append(Merchant(f"M{n:02d}", f"{WORDS[n - 1]} {KINDS[n % 3]}", region,
                                round(lat + dy / MI_LAT, 5), round(lon + dx / MI_LON, 5),
                                ((n * 5) % 7 - 3) / 100))
    return tuple(out)


MERCHANTS = _merchants()
BY_REGION = {r: [m for m in MERCHANTS if m.region == r] for r in (*YARDS, "highway")}


@dataclass(frozen=True)
class Spec:
    vehicle: str
    type: str
    department: str
    yard: str
    tank: float
    grade: str
    mpg_min: float
    mpg_max: float
    miles: tuple[int, int]
    in_service: date | None
    out_service: date | None
    long_route: bool


def _fleet() -> tuple[Spec, ...]:
    out = []
    yards = tuple(YARDS)
    for i in range(1, 37):
        v = f"V{i:02d}"
        typ = TYPE_CYCLE[(i - 1) % len(TYPE_CYCLE)]
        if v == STORY_VEHICLE:
            typ = "cargo van"
        if v == CARD_VEHICLE:
            typ = "sedan"
        tank, grade, lo, hi, a, b = SPECS[typ]
        yard = yards[(i - 1) // 12]
        long_route = typ == "box truck" and yard == "central"
        out.append(Spec(v, typ, DEPARTMENTS[(i - 1) % 4], yard, tank, grade, lo, hi, (a, b),
                        LATE_START if v == LATE_VEHICLE else None,
                        RETIRED_END if v == RETIRED_VEHICLE else None, long_route))
    return tuple(out)


FLEET = _fleet()
SPEC = {s.vehicle: s for s in FLEET}


def card_of(vehicle: str) -> str:
    return SHARED_CARD[0] if vehicle in SHARED_CARD[1] else "C" + vehicle[1:]


def offset_on(day: date) -> int:
    return -300 if day >= DST_DAY else -360


@dataclass
class Fill:
    vehicle: str
    card: str
    driver: str
    day: date
    minute: int
    second: int
    merchant: Merchant
    grade: str
    gallons: float
    price: float
    odometer: int | None
    kind: str = "normal"
    stamp_text: str = ""
    vehicle_text: str = ""
    gallons_text: str = ""
    price_text: str = ""
    amount_delta: float = 0.0
    copy_of: Fill | None = None

    @property
    def wall(self) -> datetime:
        return datetime(self.day.year, self.day.month, self.day.day) + timedelta(
            minutes=self.minute, seconds=self.second)


@dataclass
class Tel:
    vehicle: str
    day: date
    start: float
    end: float
    first: int
    last: int
    box: tuple[float, float, float, float] | None
    gap: bool = False


def _day_price(rng: random.Random) -> dict[date, float]:
    out, p = {}, 3.05
    for d in range(DAYS):
        p = min(3.35, max(2.85, p + rng.gauss(0, 0.015)))
        out[START + timedelta(days=d)] = p
    return out


def price_of(base: dict[date, float], day: date, m: Merchant, grade: str) -> float:
    p = base[day] + REGION_PRICE[m.region] + m.offset + GRADE_PRICE[grade]
    return round(round(p, 2) - 0.001, 3)


def _true_mpg(s: Spec, rng: random.Random) -> float:
    return (s.mpg_min + s.mpg_max) / 2 * (1 + rng.uniform(-0.03, 0.03))


def season(day_index: int) -> float:
    """Fleet-wide MPG factor: winter blend and cold starts cost a few percent in January."""
    return 1 - WINTER_LOSS * (1 - day_index / (DAYS - 1))


def story_mpg(day_index: int) -> float:
    """Vehicle V07's true MPG before the season and daily noise: a steady fall over the quarter."""
    return 18.4 - 7.5 * day_index / (DAYS - 1)


def _box(rng: random.Random, s: Spec, long_day: bool) -> tuple[float, float, float, float]:
    lat, lon = YARDS[s.yard]
    north, south = rng.uniform(4, 15) / MI_LAT, rng.uniform(4, 15) / MI_LAT
    west, east = rng.uniform(4, 15) / MI_LON, rng.uniform(4, 15) / MI_LON
    max_lon = HIGHWAY[1] + 8 / MI_LON if long_day else lon + east
    return (round(lat - south, 4), round(lon - west, 4), round(lat + north, 4), round(max_lon, 4))


def _drive(n: int, s: Spec, rng: random.Random, base: dict[date, float]
           ) -> tuple[list[Fill], list[Tel]]:
    """One vehicle's quarter, day by day: telematics rows and the fills it needed."""
    fills: list[Fill] = []
    tels: list[Tel] = []
    true = _true_mpg(s, rng)
    level = s.tank * (0.6 if s.vehicle == STORY_VEHICLE else rng.uniform(0.5, 0.95))
    odo = float(rng.randint(8000, 90000))
    driver = f"D{n:03d}"
    max_burn = s.miles[1] / (true * 0.95)
    last_gap = False
    for d in range(DAYS):
        day = START + timedelta(days=d)
        if day.weekday() >= 5 or not (s.in_service is None or day >= s.in_service) or (
                s.out_service is not None and day > s.out_service):
            continue
        if s.vehicle == STORY_VEHICLE:
            miles = rng.gauss(72, 5)
            mpg = story_mpg(d)
        else:
            miles = rng.uniform(*s.miles)
            mpg = true
        mpg *= season(d) * (1 + rng.gauss(0, DAY_MPG_SD))
        miles = round(miles, 1)
        # The fill happens part way through the day, after this share of its miles.
        frac = rng.uniform(0, 0.4)
        first = rng.randint(360, 430)
        last = rng.randint(930, 1090)
        long_day = s.long_route and rng.random() < 0.4
        box = None if s.vehicle in NO_BOX else _box(rng, s, long_day)
        gap = not last_gap and rng.random() < 0.03
        last_gap = gap
        tels.append(Tel(s.vehicle, day, odo, round(odo + miles, 1), first, last, box, gap))
        if s.vehicle == STORY_VEHICLE:
            due = day.weekday() in (0, 3)
        else:
            due = level < s.tank * rng.uniform(0.42, 0.58) or level - max_burn < s.tank * 0.1
        if due:
            partial = (s.vehicle not in (STORY_VEHICLE, CARD_VEHICLE)
                       and rng.random() < 0.08)
            # A full fill stops where the pump clicks off, a little short of the brim.
            target = s.tank * (rng.uniform(0.88, 0.92) if partial
                               else 1 - rng.uniform(0, CLICK_OFF))
            level -= frac * miles / mpg
            gallons = round(target - level, 3)
            level = target + frac * miles / mpg
            if long_day and rng.random() < 0.5:
                m = rng.choice(BY_REGION["highway"])
            else:
                m = rng.choice(BY_REGION[s.yard])
            minute = min(max(first + round(frac * (last - first)), 390), 1065)
            entered = None
            if rng.random() > 0.08:
                entered = round(odo + frac * miles)
                if rng.random() < 0.15:
                    entered += rng.choice((-3, -2, -1, 1, 2, 3))
            who = driver if rng.random() > 0.05 else f"D{rng.randint(37, 42):03d}"
            fills.append(Fill(s.vehicle, card_of(s.vehicle), who, day, minute,
                              rng.randint(0, 59), m, s.grade, gallons,
                              price_of(base, day, m, s.grade), entered,
                              "partial" if partial else "normal"))
        level -= miles / mpg
        odo = round(odo + miles, 1)
        if level < 0:
            raise AssertionError(f"{s.vehicle} ran dry on {day}")
    return fills, tels


def low_windows(s: Spec, fills: list[Fill], tels: list[Tel], k: int = 3) -> int:
    """How many k-fill MPG windows of one vehicle fall below its range (the README method)."""
    start = {t.day: t.start for t in tels}
    out = 0
    for i in range(k, len(fills)):
        miles = start[fills[i].day] - start[fills[i - k].day]
        if miles / sum(f.gallons for f in fills[i - k + 1:i + 1]) < s.mpg_min:
            out += 1
    return out


def simulate(seed: int = SEED) -> tuple[list[Fill], list[Tel], dict[date, float]]:
    rng = random.Random(seed)
    base = _day_price(rng)
    fills: list[Fill] = []
    tels: list[Tel] = []
    for n, s in enumerate(FLEET, start=1):
        if s.vehicle != STORY_VEHICLE:
            f, t = _drive(n, s, rng, base)
        else:
            # Window MPG near the bottom of the range is noisy, so the story vehicle's own
            # stream is redrawn until exactly PLANTED["FA003"] windows fall below it.
            for attempt in range(200):
                f, t = _drive(n, s, random.Random(f"{seed}-{s.vehicle}-{attempt}"), base)
                if low_windows(s, f, t) == PLANTED["FA003"]:
                    break
            else:
                raise AssertionError("no story draw with the planted number of low windows")
        fills += f
        tels += t
    return fills, tels, base


def _area_count(fills: list[Fill], f: Fill) -> int:
    return sum(1 for o in fills if o is not f and o.day == f.day and o.grade == f.grade
               and o.kind not in ("dq",)
               and haversine(f.merchant.lat, f.merchant.lon, o.merchant.lat, o.merchant.lon) <= 30)


def build(seed: int = SEED) -> tuple[list[Fill], list[Tel]]:
    """Simulate, then plant every rule PLANTED times on otherwise clean rows."""
    fills, tels, base = simulate(seed)
    rng = random.Random(seed + 1)
    tel = {(t.vehicle, t.day): t for t in tels}
    used: set[tuple[str, date]] = set()
    keep_out = {STORY_VEHICLE, CARD_VEHICLE, CLUSTER_VEHICLE, RETIRED_VEHICLE, LATE_VEHICLE}
    by_vehicle: dict[str, list[Fill]] = {}
    for f in fills:
        by_vehicle.setdefault(f.vehicle, []).append(f)

    def ok(f: Fill) -> bool:
        seq = by_vehicle[f.vehicle]
        return (f.vehicle not in keep_out and (f.vehicle, f.day) not in used
                and f.kind in ("normal", "partial") and seq.index(f) >= 2
                and f.day > START + timedelta(days=7))

    def take(pred: Callable[[Fill], bool] | None = None) -> Fill:
        pool = [f for f in fills if ok(f) and (pred is None or pred(f))]
        f = rng.choice(pool)
        used.add((f.vehicle, f.day))
        return f

    def reprice(f: Fill, m: Merchant | None = None, grade: str | None = None) -> None:
        f.merchant = m or f.merchant
        f.grade = grade or f.grade
        f.price = price_of(base, f.day, f.merchant, f.grade)

    def has_box(f: Fill) -> bool:
        t = tel.get((f.vehicle, f.day))
        return bool(t and t.box and not t.gap and not SPEC[f.vehicle].long_route)

    def far_merchant(f: Fill) -> Merchant:
        away = {"north": "south", "south": "north", "central": "highway"}
        return rng.choice(BY_REGION[away[SPEC[f.vehicle].yard]])

    extra: list[Fill] = []

    # FA001: card C09 on V09 five times, spread out, and one other vehicle once.
    story = by_vehicle[CARD_VEHICLE]
    for k in range(5):
        f = story[len(story) - 3 - 2 * k]
        f.gallons = round(SPEC[CARD_VEHICLE].tank * rng.uniform(1.12, 1.28), 3)
        f.kind = "FA001"
        used.add((f.vehicle, f.day))
    f = take()
    f.gallons, f.kind = round(SPEC[f.vehicle].tank * rng.uniform(1.12, 1.28), 3), "FA001"

    # Cluster: one vehicle-week with three patterns on two fills.
    weeks: dict[str, list[Fill]] = {}
    for f in by_vehicle[CLUSTER_VEHICLE]:
        if by_vehicle[CLUSTER_VEHICLE].index(f) >= 2 and f.kind in ("normal", "partial"):
            weeks.setdefault(str(f.day.isocalendar()[1]), []).append(f)
    options = [(x, y) for w in weeks.values() for x in w for y in w
               if x is not y and has_box(x) and _area_count(fills, y) >= 4]
    a, b = rng.choice(options)
    used.update({(a.vehicle, a.day), (b.vehicle, b.day)})
    a.minute, a.kind = rng.randint(1210, 1340), "FA004+FA005"
    reprice(a, far_merchant(a))
    b.price, b.kind = round(round(b.price * rng.uniform(1.22, 1.32), 2) - 0.001, 3), "FA010"

    # FA002: a second fill a few hours after a full one on the same day.
    for _ in range(3):
        f = take(lambda f: f.minute <= 960)
        m = rng.choice(BY_REGION[SPEC[f.vehicle].yard])
        extra.append(Fill(f.vehicle, f.card, f.driver, f.day, f.minute + rng.randint(90, 150),
                          rng.randint(0, 59), m, f.grade, round(rng.uniform(6, 11), 3),
                          price_of(base, f.day, m, f.grade), None, "FA002"))

    # FA004 (with the cluster's late fill): one late, one early, one Monday fill moved to the
    # Sunday before.
    for kind in ("late", "early"):
        f = take()
        f.minute = rng.randint(1210, 1350) if kind == "late" else rng.randint(270, 330)
        f.kind = "FA004"
    def friday_seen(f: Fill) -> bool:
        t = tel.get((f.vehicle, f.day - timedelta(days=3)))
        return t is not None and not t.gap

    f = take(lambda f: f.day.weekday() == 0 and f.day - timedelta(days=1) != DST_DAY
             and friday_seen(f))
    f.day, f.kind = f.day - timedelta(days=1), "FA004"
    reprice(f)

    # FA005: a merchant in another area, far from base and outside the route box.
    for _ in range(2):
        f = take(has_box)
        reprice(f, far_merchant(f))
        f.kind = "FA005"

    # FA006: premium into two regular vehicles, regular into one diesel truck.
    for want, put in (("regular", "premium"), ("regular", "premium"), ("diesel", "regular")):
        f = take(lambda f, w=want: f.grade == w)
        reprice(f, grade=put)
        f.kind = "FA006"

    # FA007: the same swipe again a few minutes later.
    for _ in range(3):
        f = take(lambda f: f.minute <= 1060)
        extra.append(replace(f, minute=f.minute + rng.randint(1, 6), second=rng.randint(0, 59),
                             odometer=None, kind="FA007"))

    # FA008: two typing errors far off telematics, one entry below the one before on a day the
    # telematics unit missed.
    for _ in range(2):
        f = take(lambda f: f.odometer is not None and (f.vehicle, f.day) in tel
                 and not tel[(f.vehicle, f.day)].gap)
        f.odometer += rng.choice((1000, 2000, 9000)) + rng.randint(0, 99)
        f.kind = "FA008"

    def backwards_ok(f: Fill) -> bool:
        seq = by_vehicle[f.vehicle]
        prev = seq[seq.index(f) - 1]
        t = tel.get((f.vehicle, f.day))
        days = [x for x in tels if x.vehicle == f.vehicle]
        i = days.index(t) if t in days else -1
        return (f.odometer is not None and prev.odometer is not None and prev.kind == "normal"
                and t is not None and 0 < i < len(days) - 1 and not days[i - 1].gap
                and not days[i + 1].gap)

    f = take(backwards_ok)
    seq = by_vehicle[f.vehicle]
    prev = seq[seq.index(f) - 1]
    assert prev.odometer is not None
    f.odometer = prev.odometer - rng.randint(150, 600)
    tel[(f.vehicle, f.day)].gap = True
    f.kind = "FA008"

    # FA009: the retired vehicle's card used after its last day in service.
    rs = SPEC[RETIRED_VEHICLE]
    days = [RETIRED_END + timedelta(days=k) for k in range(3, 15)
            if (RETIRED_END + timedelta(days=k)).weekday() < 5]
    for day in sorted(rng.sample(days, 2)):
        m = rng.choice(BY_REGION[rs.yard])
        extra.append(Fill(RETIRED_VEHICLE, card_of(RETIRED_VEHICLE), "D036", day,
                          rng.randint(450, 960), rng.randint(0, 59), m, rs.grade,
                          round(rng.uniform(9, rs.tank * 0.6), 3),
                          price_of(base, day, m, rs.grade), None, "FA009"))

    # FA010: a price far above the area's median that day.
    everything = fills + extra
    for _ in range(2):
        f = take(lambda f: _area_count(everything, f) >= 5 and f.grade == SPEC[f.vehicle].grade)
        f.price = round(round(f.price * rng.uniform(1.22, 1.32), 2) - 0.001, 3)
        f.kind = "FA010"

    # Data-quality rows: extra rows built from clean ones, each with one fault.
    dq: list[Fill] = []
    for rule, n in (("DQ001", 2), ("DQ002", 2), ("DQ003", 2), ("DQ004", 2), ("DQ005", 2),
                    ("DQ006", 2)):
        for k in range(n):
            f = take()
            g = replace(f, kind="dq", minute=min(f.minute + rng.randint(20, 90), 1080),
                        odometer=None)
            if rule == "DQ001":
                g.stamp_text = (f"2026-02-30T{clock(g.minute)}:00-06:00" if k == 0 else
                                f"{g.day.month:02d}/{g.day.day:02d}/2026 {clock(g.minute)}")
            elif rule == "DQ002":
                g.vehicle_text = ("V99", "V0" + g.vehicle[1:])[k]
            elif rule == "DQ003":
                if k == 0:
                    g.gallons_text = f"{g.gallons:.3f}".replace("0", "O", 1).replace("1", "l", 1)
                    if g.gallons_text == f"{g.gallons:.3f}":
                        g.gallons_text = "12.4O0"
                else:
                    g.price_text = "n/a"
            elif rule == "DQ004":
                g.gallons = -g.gallons
            elif rule == "DQ005":
                g.amount_delta = round(rng.uniform(4, 18), 2)
            else:
                g = replace(f, kind="dq", copy_of=f)
            dq.append(g)

    kept = [t for t in tel.values() if not t.gap]
    return sorted(fills + extra + dq, key=lambda f: (f.wall, f.vehicle, f.kind == "dq")), kept


def _rows(seed: int) -> tuple[list[list[str]], list[Tel]]:
    fills, tels = build(seed)
    ids: dict[int, str] = {}
    rows = []
    for n, f in enumerate(fills, start=1):
        tid = ids[id(f.copy_of)] if f.copy_of is not None else f"T{n:05d}"
        ids[id(f)] = tid
        amount = round(f.gallons * f.price, 2) + f.amount_delta
        stamp = f.stamp_text or fmt_stamp(Stamp(f.wall, offset_on(f.day)))
        rows.append([tid, f.card, f.vehicle_text or f.vehicle, f.driver, stamp, f.merchant.id,
                     f.merchant.name, f"{f.merchant.lat:.5f}", f"{f.merchant.lon:.5f}", f.grade,
                     f.gallons_text or f"{f.gallons:.3f}", f.price_text or f"{f.price:.3f}",
                     f"{amount:.2f}", "" if f.odometer is None else str(f.odometer)])
    return rows, tels


def _csv(header: tuple[str, ...], rows: list[list[str]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


@cache
def transactions_csv(seed: int = SEED) -> str:
    return _csv(TXN_COLUMNS, _rows(seed)[0])


@cache
def telematics_csv(seed: int = SEED) -> str:
    rows = []
    for t in sorted(_rows(seed)[1], key=lambda t: (t.vehicle, t.day)):
        box = [f"{x:.4f}" for x in t.box] if t.box else ["", "", "", ""]
        rows.append([t.vehicle, t.day.isoformat(), f"{t.start:.1f}", f"{t.end:.1f}",
                     clock(t.first), clock(t.last), *box])
    return _csv(TEL_COLUMNS, rows)


def vehicles_csv() -> str:
    rows = []
    for s in FLEET:
        lat, lon = YARDS[s.yard]
        rows.append([s.vehicle, s.type, s.department, f"{s.tank:g}", s.grade, f"{lat:.5f}",
                     f"{lon:.5f}", f"{s.mpg_min:g}", f"{s.mpg_max:g}",
                     s.in_service.isoformat() if s.in_service else "",
                     s.out_service.isoformat() if s.out_service else ""])
    return _csv(VEHICLE_COLUMNS, rows)


def write_demo(folder: str | Path, inputs_only: bool = False) -> list[Path]:
    """Write the three input CSVs and policy.toml, then every output unless inputs_only."""
    from fuel_audit.analysis import analyze
    from fuel_audit.html_report import to_html
    from fuel_audit.loader import load_text
    from fuel_audit.policy import load_policy_text
    from fuel_audit.reports import findings_csv, to_json, to_text

    out = Path(folder)
    (out / "out").mkdir(parents=True, exist_ok=True)
    text, vehicles, tel = transactions_csv(), vehicles_csv(), telematics_csv()
    files = {out / "transactions.csv": text, out / "vehicles.csv": vehicles,
             out / "telematics.csv": tel, out / "policy.toml": POLICY_TOML}
    if not inputs_only:
        policy = load_policy_text(POLICY_TOML)
        an = analyze(load_text(text, policy, vehicles, tel), policy)
        files[out / "out" / "findings.csv"] = findings_csv(an)
        files[out / "out" / "report.txt"] = to_text(an)
        files[out / "out" / "report.json"] = to_json(an)
        files[out / "out" / "report.html"] = to_html(an)
    for p, t in files.items():
        p.write_text(t, encoding="utf-8", newline="\n")
    return list(files)
