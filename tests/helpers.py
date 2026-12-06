"""Small builders shared by the tests: a four-vehicle fleet, daily telematics and card rows."""

from datetime import date, timedelta

from fuel_audit.analysis import analyze
from fuel_audit.loader import parse_telematics, parse_txns, parse_vehicles
from fuel_audit.policy import default_policy

POLICY = default_policy()
D0 = date(2026, 1, 5)  # a Monday
BASE = (37.4, -96.2)
VEHICLES_CSV = (
    "vehicle,type,department,tank_gallons,fuel_grade,base_lat,base_lon,mpg_min,mpg_max,"
    "in_service,out_service\n"
    "V1,pickup,Field Service,26,regular,37.4,-96.2,13,21,,\n"
    "V2,box truck,Delivery,40,diesel,37.4,-96.2,7,12,,\n"
    "V3,sedan,Facilities,14,regular,37.4,-96.2,26,38,,2026-01-16\n"
    "V4,sedan,Grounds,14,regular,37.4,-96.2,26,38,2026-01-19,\n")
VEHICLES = parse_vehicles(VEHICLES_CSV)
TEL_HEAD = ("vehicle,date,start_odometer,end_odometer,first_ping,last_ping,min_lat,min_lon,"
            "max_lat,max_lon\n")


def odo(day, start=10000.0, miles=100.0):
    """Telematics odometer at the start of a day for the default 100 miles a day."""
    return start + miles * (day - D0).days


def tel_csv(vehicles=("V1", "V2", "V3", "V4"), days=56, start=10000.0, miles=100.0, box=True,
            skip=()):
    """One row per vehicle per calendar day from D0, 100 miles a day, a box 0.2 degrees around
    base. skip lists (vehicle, day) pairs to leave out."""
    rows = []
    for v in vehicles:
        for k in range(days):
            d = D0 + timedelta(days=k)
            if (v, d) in skip:
                continue
            b = "37.2,-96.4,37.6,-96.0" if box else ",,,"
            rows.append(f"{v},{d},{start + miles * k:.1f},{start + miles * (k + 1):.1f},"
                        f"06:00,18:00,{b}")
    return TEL_HEAD + "\n".join(rows) + "\n"


TEL = parse_telematics(tel_csv(), VEHICLES)


def stamp(day=D0, hm="09:00", offset="-06:00"):
    return f"{day.isoformat()}T{hm}:00{offset}"


def txn(txn="T1", card="C1", vehicle="V1", driver="D001", when=None, merchant="M1",
        lat=37.41, lon=-96.21, grade="regular", gallons=12.0, price=3.1, amount=None,
        odometer="", name="Test Fuel Stop", **over):
    """A clean transaction row as a dict of strings."""
    row = {"txn": txn, "card": card, "vehicle": vehicle, "driver": driver,
           "timestamp": when or stamp(), "merchant": merchant, "merchant_name": name,
           "merchant_lat": str(lat), "merchant_lon": str(lon), "grade": grade,
           "gallons": f"{gallons:.3f}" if isinstance(gallons, float) else str(gallons),
           "unit_price": f"{price:.3f}" if isinstance(price, float) else str(price),
           "amount": (f"{round(gallons * price, 2):.2f}" if amount is None else str(amount)),
           "odometer": str(odometer)}
    row.update(over)
    return row


def weekdays(n, start=D0):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def series(n=8, vehicle="V1", mpg=17.0, every=2, card="C1", prefix="S", first_gallons=12.0,
           hm="09:00"):
    """n clean fills on every `every`-th weekday; each buys what the miles since the previous
    fill burned at `mpg` (a list or a number)."""
    days = weekdays(n * every)[::every][:n]
    rows = []
    for i, d in enumerate(days):
        m = mpg[i] if isinstance(mpg, (list, tuple)) else mpg
        g = first_gallons if i == 0 else (odo(d) - odo(days[i - 1])) / m
        rows.append(txn(txn=f"{prefix}{i}", card=card, vehicle=vehicle,
                        when=stamp(d, hm), gallons=round(g, 3)))
    return rows


def ds(rows, tel=None, policy=POLICY):
    t = TEL if tel is None else parse_telematics(tel, VEHICLES)
    return parse_txns(rows, policy, VEHICLES, t)


def run(rows, tel=None, policy=POLICY):
    return analyze(ds(rows, tel, policy), policy)


def rules_of(rows, tel=None, policy=POLICY):
    an = run(rows, tel, policy)
    return sorted([i.rule for i in an.dataset.issues] + [f.rule for f in an.findings])
