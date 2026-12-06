"""Strict parsing of timestamps, dates and clock times.

A transaction timestamp is YYYY-MM-DDTHH:MM with optional :SS and an optional UTC offset
(+HH:MM, -HH:MM or Z). The wall clock (what the pump's clock read) decides the day, the week and
shift hours. When two stamps both carry an offset, the minutes between them are measured on the
UTC clock, so a pair of swipes across a daylight saving change is measured correctly. Without an
offset the wall clock is used.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

_RX = re.compile(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?(Z|[+-]\d{2}:\d{2})?")
_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_CLOCK = re.compile(r"(\d{1,2}):(\d{2})")


class ParseError(ValueError):
    """The text is not a value this tool reads."""


@dataclass(frozen=True)
class Stamp:
    wall: datetime
    offset_minutes: int | None = None

    @property
    def day(self) -> date:
        return self.wall.date()

    @property
    def utc(self) -> datetime | None:
        if self.offset_minutes is None:
            return None
        return self.wall - timedelta(minutes=self.offset_minutes)

    @property
    def minute_of_day(self) -> int:
        return self.wall.hour * 60 + self.wall.minute


def parse_stamp(text: str) -> Stamp:
    m = _RX.fullmatch(text.strip())
    if not m:
        raise ParseError(f"{text!r} is not YYYY-MM-DDTHH:MM:SS with an optional offset")
    y, mo, d, h, mi, s = (int(g) if g else 0 for g in m.groups()[:6])
    off = m.group(7)
    offset = None
    if off == "Z":
        offset = 0
    elif off:
        hh, mm = int(off[1:3]), int(off[4:6])
        if hh > 14 or mm > 59:
            raise ParseError(f"{text!r} has an impossible UTC offset")
        offset = (hh * 60 + mm) * (-1 if off[0] == "-" else 1)
    try:
        return Stamp(datetime(y, mo, d, h, mi, s), offset)
    except ValueError as e:
        raise ParseError(f"{text!r} is not a real date and time") from e


def minutes_between(a: Stamp, b: Stamp) -> float:
    """b minus a in minutes: on the UTC clock when both have an offset, else the wall clock."""
    ua, ub = a.utc, b.utc
    if ua is not None and ub is not None:
        return (ub - ua).total_seconds() / 60
    return (b.wall - a.wall).total_seconds() / 60


def parse_date(text: str) -> date:
    m = _DATE.fullmatch(text.strip())
    if not m:
        raise ParseError(f"{text!r} is not YYYY-MM-DD")
    try:
        return date(*(int(g) for g in m.groups()))
    except ValueError as e:
        raise ParseError(f"{text!r} is not a real date") from e


def parse_clock(text: str) -> int:
    """HH:MM as minutes after midnight, 00:00 to 24:00."""
    m = _CLOCK.fullmatch(text.strip())
    if not m:
        raise ParseError(f"{text!r} is not HH:MM")
    h, mi = int(m.group(1)), int(m.group(2))
    if mi > 59 or h > 24 or (h == 24 and mi):
        raise ParseError(f"{text!r} is not a clock time")
    return h * 60 + mi


def clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def fmt_stamp(s: Stamp) -> str:
    text = s.wall.strftime("%Y-%m-%dT%H:%M:%S")
    if s.offset_minutes is None:
        return text
    o = s.offset_minutes
    sign = "-" if o < 0 else "+"
    return f"{text}{sign}{abs(o) // 60:02d}:{abs(o) % 60:02d}"


def iso_week(day: date) -> str:
    y, w, _ = day.isocalendar()
    return f"{y}-W{w:02d}"
