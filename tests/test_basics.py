"""Timestamps, clock times, distances and small statistics."""

import math
from datetime import date, datetime

import pytest

from fuel_audit.geo import Box, haversine, valid_point
from fuel_audit.stats import median, pct, percentile, rnd, slope
from fuel_audit.timeparse import (
    ParseError,
    Stamp,
    clock,
    fmt_stamp,
    iso_week,
    minutes_between,
    parse_clock,
    parse_date,
    parse_stamp,
)


@pytest.mark.parametrize("text,wall,off", [
    ("2026-01-05T09:00", datetime(2026, 1, 5, 9), None),
    ("2026-01-05 09:00:30", datetime(2026, 1, 5, 9, 0, 30), None),
    ("2026-01-05T09:00:00Z", datetime(2026, 1, 5, 9), 0),
    ("2026-01-05T09:00:00-06:00", datetime(2026, 1, 5, 9), -360),
    ("2026-03-09T09:00:00-05:00", datetime(2026, 3, 9, 9), -300),
    ("2026-01-05T09:00:00+05:30", datetime(2026, 1, 5, 9), 330),
    ("  2026-01-05T09:00  ", datetime(2026, 1, 5, 9), None)])
def test_parse_stamp(text, wall, off):
    s = parse_stamp(text)
    assert s.wall == wall and s.offset_minutes == off


@pytest.mark.parametrize("text", ["", "2026-1-5T09:00", "2026-02-29T09:00", "2026-01-05T24:00",
                                  "2026-01-05T09:60", "2026-01-05T09:00:00+15:00",
                                  "2026-01-05T09:00:00+05:60", "2026-01-05T09", "noon"])
def test_parse_stamp_rejects(text):
    with pytest.raises(ParseError):
        parse_stamp(text)


def test_utc_and_day():
    s = parse_stamp("2026-01-05T23:30:00-06:00")
    assert s.utc == datetime(2026, 1, 6, 5, 30) and s.day == date(2026, 1, 5)
    assert Stamp(datetime(2026, 1, 5)).utc is None


def test_minute_of_day():
    assert parse_stamp("2026-01-05T13:45").minute_of_day == 825


def test_minutes_between_across_dst():
    a = parse_stamp("2026-03-08T01:58:00-06:00")
    b = parse_stamp("2026-03-08T03:01:00-05:00")
    assert minutes_between(a, b) == 3


def test_minutes_between_without_offset_uses_wall():
    a, b = parse_stamp("2026-03-08T01:58"), parse_stamp("2026-03-08T03:01:00-05:00")
    assert minutes_between(a, b) == 63


@pytest.mark.parametrize("text", ["2026-01-05T09:00:00-06:00", "2026-01-05T09:00:00",
                                  "2026-01-05T09:00:00+05:30", "2026-01-05T09:00:00+00:00"])
def test_fmt_stamp_round_trip(text):
    assert fmt_stamp(parse_stamp(text)) == text


def test_fmt_stamp_z_becomes_offset():
    assert fmt_stamp(parse_stamp("2026-01-05T09:00:00Z")) == "2026-01-05T09:00:00+00:00"


@pytest.mark.parametrize("text,m", [("00:00", 0), ("06:00", 360), ("9:05", 545),
                                    ("23:59", 1439), ("24:00", 1440)])
def test_parse_clock(text, m):
    assert parse_clock(text) == m


@pytest.mark.parametrize("text", ["24:01", "25:00", "12:60", "1200", "", "ab:cd"])
def test_parse_clock_rejects(text):
    with pytest.raises(ParseError):
        parse_clock(text)


@pytest.mark.parametrize("m,text", [(0, "00:00"), (545, "09:05"), (1439, "23:59")])
def test_clock(m, text):
    assert clock(m) == text


@pytest.mark.parametrize("text", ["2026-02-30", "2026-1-1", "", "01/05/2026"])
def test_parse_date_rejects(text):
    with pytest.raises(ParseError):
        parse_date(text)


def test_parse_date():
    assert parse_date(" 2026-01-05 ") == date(2026, 1, 5)


@pytest.mark.parametrize("d,w", [(date(2026, 1, 5), "2026-W02"), (date(2026, 1, 1), "2026-W01"),
                                 (date(2025, 12, 29), "2026-W01"), (date(2026, 3, 8), "2026-W10"),
                                 (date(2026, 4, 5), "2026-W14")])
def test_iso_week(d, w):
    assert iso_week(d) == w


# Distances
def test_haversine_zero():
    assert haversine(37.4, -96.2, 37.4, -96.2) == 0


def test_haversine_one_degree_latitude():
    assert abs(haversine(37.0, -96.0, 38.0, -96.0) - 69.09) < 0.05


def test_haversine_symmetric():
    assert haversine(37.0, -96.0, 38.0, -95.0) == pytest.approx(haversine(38.0, -95.0, 37.0, -96.0))


def test_haversine_longitude_shrinks_with_latitude():
    assert haversine(60, 0, 60, 1) < haversine(0, 0, 0, 1)


def test_haversine_antipodes():
    assert haversine(0, 0, 0, 180) == pytest.approx(math.pi * 3958.8)


BOX = Box(37.2, -96.4, 37.6, -96.0)


@pytest.mark.parametrize("lat,lon,inside", [(37.4, -96.2, True), (37.2, -96.4, True),
                                            (37.6, -96.0, True), (37.7, -96.2, False),
                                            (37.4, -95.9, False)])
def test_box_contains(lat, lon, inside):
    assert BOX.contains(lat, lon) is inside


def test_box_distance_inside_is_zero():
    assert BOX.distance(37.3, -96.3) == 0.0


def test_box_distance_north():
    assert BOX.distance(37.7, -96.2) == pytest.approx(haversine(37.7, -96.2, 37.6, -96.2))


def test_box_distance_corner():
    assert BOX.distance(37.8, -95.8) == pytest.approx(haversine(37.8, -95.8, 37.6, -96.0))


@pytest.mark.parametrize("lat,lon,ok", [(0, 0, True), (90, 180, True), (-90, -180, True),
                                        (91, 0, False), (0, 181, False)])
def test_valid_point(lat, lon, ok):
    assert valid_point(lat, lon) is ok


# Statistics
@pytest.mark.parametrize("vals,p,expected", [([1, 2, 3, 4], 50, 2.5), ([5], 90, 5),
                                             ([1, 2, 3, 4, 5], 90, 4.6), ([3, 1, 2], 0, 1),
                                             ([3, 1, 2], 100, 3)])
def test_percentile(vals, p, expected):
    assert percentile(vals, p) == pytest.approx(expected)


def test_percentile_errors():
    with pytest.raises(ValueError):
        percentile([], 50)
    with pytest.raises(ValueError):
        percentile([1], 101)


def test_median_even_and_odd():
    assert median([4, 1, 3]) == 3 and median([4, 1, 3, 2]) == 2.5


@pytest.mark.parametrize("x,places,out", [(-0.04, 1, 0.0), (-0.004, 2, 0.0), (1.25, 1, 1.2),
                                          (-1.26, 1, -1.3), (0.0, 1, 0.0)])
def test_rnd_never_negative_zero(x, places, out):
    v = rnd(x, places)
    assert v == out and math.copysign(1, v) == math.copysign(1, out or 1.0)


def test_slope_line():
    assert slope([0, 1, 2, 3], [1, 3, 5, 7]) == pytest.approx(2)


def test_slope_flat_and_degenerate():
    assert slope([0, 1, 2], [5, 5, 5]) == 0 and slope([1, 1], [1, 2]) == 0 and slope([1], [1]) == 0


def test_slope_length_mismatch():
    with pytest.raises(ValueError):
        slope([1, 2], [1])


@pytest.mark.parametrize("a,b,out", [(1, 4, 25.0), (0, 0, 0.0), (1, 3, 33.3), (2, 2, 100.0)])
def test_pct(a, b, out):
    assert pct(a, b) == out
