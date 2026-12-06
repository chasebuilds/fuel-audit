"""Rule ids: data-quality errors DQ001 and up, review patterns FA001 and up.

A data-quality error means the row cannot be read or trusted, so it leaves the analysis. A
review pattern is something worth a second look on a row that was read fine; it stays in every
total, and it is never a conclusion about what happened or who did it.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    id: str
    severity: str  # "error" (data quality) or "review" (pattern to review)
    title: str


_ALL = (
    Rule("DQ001", "error", "Unreadable timestamp"),
    Rule("DQ002", "error", "Unknown vehicle"),
    Rule("DQ003", "error", "Unreadable value"),
    Rule("DQ004", "error", "Gallons zero or negative"),
    Rule("DQ005", "error", "Amount is not gallons times unit price"),
    Rule("DQ006", "error", "Duplicate transaction id"),
    Rule("FA001", "review", "Gallons over tank capacity"),
    Rule("FA002", "review", "Fill too close to the previous one for the miles driven"),
    Rule("FA003", "review", "MPG between fills outside the vehicle's range"),
    Rule("FA004", "review", "Fill outside shift hours or on a weekend"),
    Rule("FA005", "review", "Merchant far from base and from the day's route"),
    Rule("FA006", "review", "Fuel grade differs from the vehicle's"),
    Rule("FA007", "review", "Possible duplicate swipe"),
    Rule("FA008", "review", "Odometer entry disagrees with telematics or goes backwards"),
    Rule("FA009", "review", "Card used on a vehicle not in service"),
    Rule("FA010", "review", "Price per gallon far above the area's median that day"),
)
RULES: dict[str, Rule] = {r.id: r for r in _ALL}
DATA_RULES = tuple(r.id for r in _ALL if r.severity == "error")
REVIEW_RULES = tuple(r.id for r in _ALL if r.severity == "review")
