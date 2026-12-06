"""Plain data classes: one card transaction, one vehicle, one telematics day and one finding."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fuel_audit.geo import Box
from fuel_audit.rules import RULES
from fuel_audit.timeparse import Stamp, iso_week

TXN_COLUMNS = ("txn", "card", "vehicle", "driver", "timestamp", "merchant", "merchant_name",
               "merchant_lat", "merchant_lon", "grade", "gallons", "unit_price", "amount",
               "odometer")
VEHICLE_COLUMNS = ("vehicle", "type", "department", "tank_gallons", "fuel_grade", "base_lat",
                   "base_lon", "mpg_min", "mpg_max", "in_service", "out_service")
TEL_COLUMNS = ("vehicle", "date", "start_odometer", "end_odometer", "first_ping", "last_ping",
               "min_lat", "min_lon", "max_lat", "max_lon")
GRADES = ("regular", "premium", "diesel")


@dataclass(frozen=True)
class Finding:
    rule: str
    line: int
    txn: str
    vehicle: str
    field: str
    text: str
    savings: float = 0.0  # dollars, only if the pattern is confirmed

    @property
    def severity(self) -> str:
        return RULES[self.rule].severity


@dataclass
class Txn:
    """One fuel card transaction as read from the card export."""

    line: int
    txn: str
    card: str
    vehicle: str
    driver: str
    stamp: Stamp | None
    merchant: str
    merchant_name: str
    lat: float | None
    lon: float | None
    grade: str
    gallons: float | None
    unit_price: float | None
    amount: float | None
    odometer: float | None
    raw: dict[str, str] = field(default_factory=dict)

    @property
    def day(self) -> date:
        assert self.stamp is not None
        return self.stamp.day

    @property
    def week(self) -> str:
        return iso_week(self.day)

    @property
    def month(self) -> str:
        return self.day.isoformat()[:7]


@dataclass(frozen=True)
class Vehicle:
    vehicle: str
    type: str
    department: str
    tank: float
    grade: str
    base_lat: float
    base_lon: float
    mpg_min: float
    mpg_max: float
    in_service: date | None
    out_service: date | None  # last day in service, inclusive

    def in_service_on(self, day: date) -> bool:
        return ((self.in_service is None or day >= self.in_service)
                and (self.out_service is None or day <= self.out_service))


@dataclass(frozen=True)
class TelDay:
    """One vehicle's telematics summary for one day."""

    vehicle: str
    day: date
    start: float
    end: float
    first_ping: int  # minutes after midnight
    last_ping: int
    box: Box | None

    @property
    def miles(self) -> float:
        return self.end - self.start
