# fuel-audit

[![ci](https://github.com/chasebuilds/fuel-audit/actions/workflows/ci.yml/badge.svg)](https://github.com/chasebuilds/fuel-audit/actions) ![python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue) ![license MIT](https://img.shields.io/badge/license-MIT-green)

Fleet fuel card audit, run on three files a fleet already has: the fuel card export (one row per
transaction), the vehicle list (tank size, fuel grade, base, expected MPG range, service dates)
and a daily telematics summary (odometer at start and end of day, first and last ping, and an
optional route box). It checks every transaction against the vehicle and the day it belongs to:
gallons over tank capacity, a fill too soon after the last one for the miles driven, MPG between
fills outside the vehicle's range, fills outside shift hours, merchants far from base and from
that day's route, the wrong fuel grade, duplicate swipes, odometer entries that disagree with
telematics or go backwards, cards used on a vehicle not in service, and prices far above the
area's median that day. Ten review rules `FA001` to `FA010` and six data-quality rules `DQ001`
to `DQ006` say what was seen and where. The output is a review queue ranked by the number of
different patterns per vehicle-week, an MPG trend per vehicle, cost by vehicle, department and
month, and potential savings if confirmed, as text, JSON, CSV and a single-file HTML report with
inline SVG charts, tabs, and light and dark themes.

**Who it's for:** fleet managers, fuel program administrators and internal auditors who have a
fuel card export and telematics, and want a short, ranked list of patterns to review before they
call a driver, a depot or a maintenance shop.

**All data in this repository is synthetic.** The demo comes from a seeded generator in the
repo and describes Synthetic Fleet Co. (fictional): invented yards, vehicles, cards, drivers
(ids such as D014, no names) and merchants with made-up names. Coordinates are synthetic points
with no address behind them, and no real station brand appears anywhere. Do not put real card
numbers, driver names or a real fleet's data into the demo folders, an issue or a pull request.

**These are patterns to review, not conclusions.** A fill over tank capacity can be a jerry can
for a mower, a close fill can be a top-off before a long run, a far merchant can be a detour,
and a falling MPG is often a maintenance problem. Nothing here says what happened or who did
it, and the queue ranks what to read first, not anyone's conduct. Savings are what would come
back only if a pattern is confirmed. Every threshold in `policy.toml` is a local example.

![Overview of the fuel-audit report, light theme](docs/overview-light.png)

![MPG between fills for the story vehicle, dark theme](docs/mpg-dark.png)

[Live example report](https://chasebuilds.github.io/fuel-audit/example-report.html) (the committed demo, rendered from synthetic data).

## What it answers

Numbers below are from the committed synthetic demo (`examples/demo/transactions.csv`, 13
weeks, 36 vehicles at three yards).

- How clean is the feed? 868 card rows from 2026-01-05 to 2026-04-03; 12 have a data-quality error and leave the analysis, leaving 856. Every rule fires exactly the number of times the generator planted it, and nothing else fires, on the main seed and on seeds 1 to 4.
- What should we look at first? 37 review findings sit on 36 transactions in 32 vehicle-weeks. The first in the queue is V15 in 2026-W10, with 3 different patterns (FA004, FA005, FA010) on two fills.
- What changed, and when? Vehicle V07's MPG fell steadily from 16.4 to 12.6 (23.2% lower, -0.52 MPG a week over 23 fill windows) and has stayed below its expected 13 to 21 since 2026-03-16, while its median fill stayed at 49.7% of the tank with none over capacity. Separately, card C09 shows 5 fills over tank capacity on vehicle V09, and none of that vehicle's 8 scored MPG windows is out of range (windows holding an over-capacity fill are not scored). The code finds both, and says they are different patterns on a different card and vehicle; neither is hard-coded.
- What does fuel cost? $48,932.51 for 9,709.9 gallons of regular, 5,013.1 of diesel and 22.8 of premium, over 215,520 telematics miles. Gallons are never added across grades.
- What could come back? $464.17 if every pattern were confirmed, each transaction counted once at its largest estimate; duplicate swipes (FA007) are the largest share at $136.21. Off-hours fills, far merchants and odometer slips carry no dollar estimate.
- What could not be checked? 76 fills have no odometer entry, 348 prices had too few nearby fills that day to compare, 68 vehicle working days have no telematics row, and 47 MPG windows were skipped.

Planted in the demo: two rows each for `DQ001` to `DQ006`; `FA001` 6 (5 of them on card C09), `FA002` 3, `FA003` 7 (all on V07), `FA004` 4, `FA005` 3, `FA006` 3, `FA007` 3, `FA008` 3, `FA009` 2 and `FA010` 3. Noise that must not fire is planted too: partial fills, missed odometer entries, odometer typing slips of a few miles, one-day telematics gaps, MPG that moves day to day and runs a few percent lower in January, fills made part way through the day, pumps that click off a little short of full, vehicles that report no route box, the daylight saving change on 2026-03-08, two vehicles sharing one card, long-route trucks that fill far from base inside their route, and prices that move by day and differ by area.

- Stdlib only at runtime (Python 3.11+). No dependencies.
- 1032 tests (the suite collects 1032 when this was written), ruff clean.
- Everything is deterministic: the generator is seeded with `random.Random(int)` and every check is plain code.
- Related: [freight-audit](https://github.com/chasebuilds/freight-audit), freight invoice audit, and
  [route-opt](https://github.com/chasebuilds/route-opt), fleet routing, built the same way.

## Quickstart

```text
pip install -e ".[dev]"
fuel-audit demo examples/demo
fuel-audit check examples/demo/transactions.csv
fuel-audit check examples/demo/transactions.csv --rule FA001
fuel-audit report examples/demo/transactions.csv
fuel-audit report examples/demo/transactions.csv --format html -o report.html
fuel-audit report examples/demo/transactions.csv --format json
fuel-audit policy -o my-policy.toml
fuel-audit report transactions.csv --vehicles vehicles.csv --telematics telematics.csv --policy my-policy.toml
fuel-audit rules
```

`check` writes every finding as CSV and exits 1 when any data-quality error exists; review
patterns alone exit 0. `vehicles.csv` and `telematics.csv` are read from the transactions file's
folder unless `--vehicles` or `--telematics` says otherwise. The HTML report opens a tab from the
query string, such as `report.html?tab=mpg&theme=dark`.

## Input

`transactions.csv` has one row per card transaction. Required columns: `txn, card, vehicle,
driver, timestamp, merchant, merchant_lat, merchant_lon, grade, gallons, unit_price, amount`.
Optional: `merchant_name` and `odometer` (what the driver typed at the pump; blank is allowed).
`grade` is `regular`, `premium` or `diesel`. Timestamps are `YYYY-MM-DDTHH:MM:SS` with an
optional UTC offset such as `-06:00` (a space works too, seconds are optional).

`vehicles.csv` has `vehicle, type, department, tank_gallons, fuel_grade, base_lat, base_lon,
mpg_min, mpg_max` and optional `in_service, out_service` dates (inclusive). `telematics.csv` has
one row per vehicle and day: `vehicle, date, start_odometer, end_odometer, first_ping,
last_ping` and an optional route box `min_lat, min_lon, max_lat, max_lon` (all four or none).
Anything wrong in these two reference files stops the run with its line number.

## Definitions

| Term | Meaning |
| --- | --- |
| fill | an analyzed transaction on a vehicle in service that is not a duplicate swipe. A fill is read as filling the tank, counted at the start of its day for telematics miles |
| telematics odometer | the day's start reading; on a day without a row, the end reading of the latest earlier day with one (the vehicle was parked, or the unit missed only that day) |
| MPG window | the telematics miles from fill i - k to fill i divided by the gallons of fills i - k + 1 to i, with k = `mpg_window_fills` (3). Using k fills lets a partial fill inside the window cancel out, because the next full fill buys what it left. A window is skipped when one of its fills is already FA001 or FA002 (so the same gallons are not reported twice), when a row of that vehicle left the analysis inside it, or when an odometer is unknown. A vehicle needs at least k + 1 fills |
| MPG trend | per vehicle, the median of the first and last third of its windows, and the least-squares slope of window MPG on time, in MPG a week |
| haversine | great-circle distance in miles on a sphere of radius 3958.8 miles, used for merchant to base, merchant to route box and the price area |
| route box | the day's telematics bounding box; the distance to it is zero inside and the haversine to the nearest edge point outside |
| area median | the median unit price of the other analyzed fills of the same grade on the same day within `price_area_miles` (30) of the merchant; needs `price_min_n` (3) of them |
| shift hours | wall clock at the pump, `shift_start` to `shift_end` (06:00 to 19:00) on days not in `weekend_days` |
| clock | the wall clock decides the day, week and shift; minutes between two swipes use the UTC offset when both stamps carry one, so a pair across a daylight saving change is measured correctly |
| vehicle-week | one vehicle and one ISO week (Monday to Sunday), from the fill's wall-clock date |
| review queue | every vehicle-week with at least one pattern, ranked by the number of different patterns, then findings, then potential savings. It is an order to read in, not a score: several unrelated patterns in one week deserve a look first, and each can still have an ordinary explanation |
| savings if confirmed | dollars that would come back only if the pattern is confirmed: gallons over the tank (FA001), gallons the miles could not burn at the vehicle's lowest MPG (FA002, FA003 low, on the fill's own interval so overlapping windows do not count twice), the grade price difference (FA006), the whole amount (FA007, FA009) and the price over the area median (FA010). FA004, FA005 and FA008 carry no estimate. A transaction with several patterns counts once, at its largest estimate |
| story | the vehicle whose window MPG falls most (first third against last third, at least `story_min_drop_pct` (15%) over at least `story_min_windows` (8) windows, with a falling slope), told with its fill sizes; and the card with the most over-capacity fills (at least 3), told with that vehicle's MPG |

A row with a data-quality error leaves the analysis: it is in no total, no price comparison and
no MPG window. A review pattern never removes a row. Gallons are always reported per grade,
dollars, gallons and miles are never added together, and a tile note explains where counts
overlap (findings, transactions and vehicle-weeks).

## Rules

| Rule | Severity | What it flags |
| --- | --- | --- |
| DQ001 | error | Unreadable timestamp (not a real date and time, or not the documented form) |
| DQ002 | error | Unknown vehicle: not in the vehicles file |
| DQ003 | error | Unreadable value: a blank id, a number that does not read, a point off the Earth, an unknown grade |
| DQ004 | error | Gallons zero or negative (a reversal or credit belongs in its own feed) |
| DQ005 | error | Amount is not gallons times unit price, beyond `amount_tolerance` ($0.02) of rounding |
| DQ006 | error | Duplicate transaction id (the later row) |
| FA001 | review | Gallons over tank capacity, beyond `tank_tolerance_pct` (5%) |
| FA002 | review | Fill too close to the previous one for the miles driven: more than 5 gallons within 30 telematics miles of the vehicle's previous fill |
| FA003 | review | MPG between fills outside the vehicle's range, by the MPG window above |
| FA004 | review | Fill outside shift hours or on a weekend, with the vehicle's telematics activity that day for context |
| FA005 | review | Merchant far from base (over 40 miles) and from the day's route (over 10 miles outside the route box); not checked on a day without a box |
| FA006 | review | Fuel grade differs from the vehicle's |
| FA007 | review | Possible duplicate swipe: same card, merchant and amount within 10 minutes (the later one) |
| FA008 | review | Odometer entry disagrees with telematics (outside the day's start to end by over 25 miles) or goes backwards from the previous accepted entry |
| FA009 | review | Card used on a vehicle not in service that day; the other vehicle checks are skipped for it |
| FA010 | review | Price per gallon more than 12% above the area's median that day |

## Scope

This is an analytics sketch built from general knowledge of how fleets review fuel card data. It
is not a card program's control system, not a driver monitoring tool, not a maintenance system,
and not a finding about any person. It reads three files and points at patterns; people with the
context decide what they mean.

## Development

```text
python -m venv .venv
.venv/bin/pip install -e ".[dev]"     # on Windows: .venv\Scripts\pip
ruff check .
python -m pytest
```

The tests also run without installing: `pyproject.toml` puts `src` on the path, and the tests
that start `python -m fuel_audit` set `PYTHONPATH` for the child. The demo is regenerated byte
for byte by `fuel-audit demo examples/demo`; a test compares it with the committed files, and
`docs/example-report.html` is the same file as `examples/demo/out/report.html`.
