"""The policy file: defaults, validation and every key it reads."""

import pytest

from fuel_audit.policy import (
    POLICY_TOML,
    PolicyError,
    default_policy,
    load_policy,
    load_policy_text,
)

P = default_policy()


def test_defaults():
    assert (P.shift_start, P.shift_end, P.weekend_days) == (360, 1140, (5, 6))
    assert (P.tank_tolerance_pct, P.close_fill_miles, P.close_fill_gallons) == (5, 30, 5)
    assert (P.mpg_window_fills, P.far_from_base_miles, P.route_margin_miles) == (3, 40, 10)
    assert (P.duplicate_minutes, P.odometer_tolerance_miles) == (10, 25)
    assert (P.price_area_miles, P.price_above_median_pct, P.price_min_n) == (30, 12, 3)
    assert (P.amount_tolerance, P.story_min_windows, P.story_min_drop_pct,
            P.story_min_card_fills) == (0.02, 8, 15, 3)


def test_name_and_fictional_company():
    assert P.name == "Example fleet fuel policy"
    assert "Synthetic Fleet Co. (fictional)" in POLICY_TOML


def test_empty_policy_uses_defaults():
    p = load_policy_text("")
    assert p.shift_start == 360 and p.name == "local policy"


@pytest.mark.parametrize("day,on", [(0, True), (4, True), (5, False), (6, False)])
def test_on_shift_by_day(day, on):
    assert P.on_shift(day, 600) is on


@pytest.mark.parametrize("minute,on", [(359, False), (360, True), (1139, True), (1140, False)])
def test_on_shift_by_minute(minute, on):
    assert P.on_shift(0, minute) is on


@pytest.mark.parametrize("line,msg", [
    ('shift_start = "19:00"', "before shift_end"),
    ('shift_start = 6', "clock time"),
    ('shift_end = "25:00"', "shift_end"),
    ('weekend_days = "Sat"', "list"),
    ('weekend_days = ["Funday"]', "not a day"),
    ('weekend_days = ["Sat", "saturday"]', "duplicate"),
    ('weekend_days = ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]', "every day"),
    ("tank_tolerance_pct = -1", "tank_tolerance_pct"),
    ("tank_tolerance_pct = true", "tank_tolerance_pct"),
    ("close_fill_miles = 0", "close_fill_miles"),
    ('close_fill_gallons = "5"', "close_fill_gallons"),
    ("mpg_window_fills = 0", "mpg_window_fills"),
    ("mpg_window_fills = 2.5", "mpg_window_fills"),
    ("far_from_base_miles = 0", "far_from_base_miles"),
    ("duplicate_minutes = 0", "duplicate_minutes"),
    ("price_area_miles = -3", "price_area_miles"),
    ("price_above_median_pct = 0", "price_above_median_pct"),
    ("price_min_n = 0", "price_min_n"),
    ("amount_tolerance = -0.01", "amount_tolerance"),
    ("story_min_windows = 1", "story_min_windows"),
    ("story_min_drop_pct = 0", "story_min_drop_pct"),
    ("story_min_card_fills = 0", "story_min_card_fills"),
])
def test_bad_values(line, msg):
    with pytest.raises(PolicyError, match=msg):
        load_policy_text("[policy]\n" + line + "\n")


@pytest.mark.parametrize("names,days", [(["Sat", "Sun"], (5, 6)), (["sunday"], (6,)),
                                        ([], ()), (["Fri", "sat"], (4, 5))])
def test_weekend_days(names, days):
    text = "[policy]\nweekend_days = [" + ", ".join(f'"{n}"' for n in names) + "]\n"
    assert load_policy_text(text).weekend_days == days


def test_policy_not_a_table():
    with pytest.raises(PolicyError, match="table"):
        load_policy_text('policy = "x"\n')


def test_bad_toml():
    with pytest.raises(PolicyError, match="TOML"):
        load_policy_text("[policy\n")


def test_load_policy_none_is_default():
    assert load_policy(None) == P


def test_load_policy_file(tmp_path):
    f = tmp_path / "p.toml"
    f.write_text(POLICY_TOML.replace("price_min_n = 3", "price_min_n = 5"), encoding="utf-8")
    assert load_policy(f).price_min_n == 5


def test_load_policy_missing(tmp_path):
    with pytest.raises(PolicyError, match="cannot read"):
        load_policy(tmp_path / "none.toml")


@pytest.mark.parametrize("key", ["shift_start", "shift_end", "weekend_days", "tank_tolerance_pct",
                                 "close_fill_miles", "close_fill_gallons", "mpg_window_fills",
                                 "far_from_base_miles", "route_margin_miles",
                                 "duplicate_minutes", "odometer_tolerance_miles",
                                 "price_area_miles", "price_above_median_pct", "price_min_n",
                                 "amount_tolerance", "story_min_windows", "story_min_drop_pct",
                                 "story_min_card_fills"])
def test_every_key_is_in_the_example_file(key):
    assert f"\n{key} = " in POLICY_TOML


def test_example_says_examples_not_standards():
    assert "LOCAL POLICY EXAMPLES" in POLICY_TOML and "not a standard" in POLICY_TOML
