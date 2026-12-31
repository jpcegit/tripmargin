from decimal import Decimal as D

import pytest

from tripmargin import CLEAR, INSIDE, OFF, ON_LINE, UNSETTLED, Plant, SettingsError, Stage, check, check_stage


def stage(quantity="voltage", pickup="1.3", delay="0.5", **kw):
    kw = {k: D(v) if k in ("window", "pickup_tolerance", "delay_tolerance") and v is not None else v for k, v in kw.items()}
    return Stage("s", quantity, D(pickup), D(delay), **kw)


def judge(s, type="other", **offsets):
    return check_stage(Plant("p", type, (s,), {k: (D(a), D(b)) for k, (a, b) in offsets.items()}), s)


# How the voltage is measured (Attachment 1, item 10)

def test_instant_trip_on_a_single_point_is_not_allowed_even_above_the_zone():
    r = judge(stage(delay="0.0002", window="0"))
    assert r.status == INSIDE and r.reasons[0].clause == "Attachment 1, item 10"


def test_instant_trip_with_one_cycle_of_filtering_is_fine():
    assert judge(stage(delay="0", window="0.0166")).status == CLEAR
    assert judge(stage(delay="0", window="0.0165")).status == INSIDE


def test_instant_trip_with_unknown_measuring_is_not_called_clear():
    r = judge(stage(delay="0"))
    assert r.status == UNSETTLED and "window" in r.fixes[0]


def test_unknown_measuring_never_softens_a_level_that_is_already_inside():
    assert judge(stage(pickup="1.15", delay="0")).status == INSIDE


# How frequency is measured (Attachment 2, item 3)

def test_single_point_frequency_is_not_allowed():
    assert judge(stage("frequency", "56", "5", side="under", window="0")).status == INSIDE


def test_fast_frequency_trip_with_unknown_measuring_is_not_settled():
    assert judge(stage("frequency", "56", "0.02", side="under")).status == UNSETTLED
    assert judge(stage("frequency", "56", "0.05", side="under")).status == CLEAR


# Where it is set

def test_a_terminal_setting_is_not_called_clear_without_the_voltage_difference():
    r = judge(stage(location="inverter"))
    assert r.status == UNSETTLED and "less than 0.1 pu" in r.notes[0]


def test_voltage_difference_uses_the_strictest_end():
    # Overvoltage 1.22 at the inverter, which can sit 0.03 above the high side:
    # it can act at 1.19 on the high side, where the plant must stay on for 1 s.
    s = stage(pickup="1.22", location="inverter")
    assert judge(s, inverter=("0.03", "0.03")).status == INSIDE
    assert judge(s, inverter=("0", "0.01")).status == CLEAR
    assert judge(s, inverter=("0", "0.03")).status == UNSETTLED
    # Undervoltage 0.71 for 4 s: clear once the inverter sits 0.02 above.
    s = stage(pickup="0.71", delay="4", side="under", location="inverter")
    assert judge(s, inverter=("0.02", "0.02")).status == CLEAR
    assert judge(s, inverter=("0", "0")).status == INSIDE


def test_frequency_needs_no_voltage_difference():
    assert judge(stage("frequency", "62.5", "5", window="0.1", location="inverter")).status == CLEAR


# Measuring error

def test_tolerance_can_reach_the_zone():
    assert judge(stage(pickup="1.21")).status == CLEAR
    assert judge(stage(pickup="1.21", pickup_tolerance="0.01")).status == ON_LINE
    assert judge(stage(pickup="1.15", delay="1.05", delay_tolerance="0.1")).status == ON_LINE


# Blocking current instead of tripping (Requirement R2)

def test_blocking_is_only_allowed_below_a_tenth():
    assert judge(stage(pickup="0.10", delay="0", side="under", action="block")).status == ON_LINE
    assert judge(stage(pickup="0.09", delay="0", side="under", action="block")).status == CLEAR
    assert judge(stage(pickup="0.09", delay="0", side="under", window="0.02")).status == INSIDE  # tripping isn't
    assert judge(stage(pickup="0.9", delay="0", side="under", action="block")).status == INSIDE


# Quantities with a single limit

@pytest.mark.parametrize("pickup,window,expected", [
    ("4.9", "0.5", INSIDE), ("5.5", "0.05", UNSETTLED), ("5.5", None, UNSETTLED), ("5.5", "0.1", UNSETTLED),
])
def test_rate_of_change(pickup, window, expected):
    assert judge(stage("rocof", pickup, "0", window=window)).status == expected


def test_phase_jump_is_never_called_clear():
    assert judge(stage("phase_jump", "15", "0")).status == INSIDE
    assert judge(stage("phase_jump", "35", "0")).status == UNSETTLED


@pytest.mark.parametrize("count,window,expected", [
    ("4", "10", INSIDE), ("5", "10", CLEAR), ("5", "60", INSIDE), ("5", None, UNSETTLED),
])
def test_deviation_count(count, window, expected):
    assert judge(stage("deviation_count", count, "0", window=window)).status == expected


# Plant level and input mistakes

def test_worst_stage_decides_and_off_stages_are_left_out():
    bad = stage(pickup="1.15", delay="0.1", enabled=False)
    outcome = check(Plant("p", "other", (stage(), bad)))
    assert outcome.status == CLEAR and outcome.results[1].status == OFF
    assert check(Plant("p", "other", (stage(), stage(pickup="1.15")))).status == INSIDE


@pytest.mark.parametrize("kw,words", [
    ({"pickup": "110"}, "per unit"),
    ({"quantity": "frequency", "pickup": "0.95"}, "Hz"),
    ({"quantity": "current"}, "quantity"),
    ({"delay": "-1"}, "delay"),
    ({"side": "below"}, "side"),
    ({"quantity": "rocof", "side": "under"}, "side"),
    ({"quantity": "frequency", "pickup": "57", "action": "block"}, "voltage"),
    ({"quantity": "deviation_count", "pickup": "4.5"}, "whole"),
])
def test_mistakes_are_named(kw, words):
    with pytest.raises(SettingsError, match=words):
        stage(**kw)


def test_unknown_plant_type():
    with pytest.raises(SettingsError, match="wind"):
        Plant("p", "solar", (stage(),))


def test_strict_reading_note_adds_up_the_bands():
    r = judge(stage(pickup="0.9", delay="7", side="under"))
    assert any("10.84 s" in n for n in r.notes)  # 6 + 3 + 1.2 + 0.32 + 0.32


@pytest.mark.parametrize(("side", "pickup", "delay", "offsets", "edge"), [
    ("over", "1.22", "0.5", ("0.03", "0.04"), "1.24"),
    ("under", "0.71", "4", ("-0.02", "0"), "0.68"),
])
def test_pickup_boundary_is_given_at_the_measurement_point(side, pickup, delay, offsets, edge):
    s = stage(pickup=pickup, delay=delay, side=side, location="inverter")
    result = judge(s, inverter=offsets)
    assert result.status == INSIDE
    assert any(f"{edge} pu" in fix and "inverter" in fix for fix in result.fixes)
    moved = stage(pickup=edge, delay=delay, side=side, location="inverter")
    assert judge(moved, inverter=offsets).status == ON_LINE


def test_offset_does_not_create_a_fictitious_positive_pickup():
    s = stage(pickup="0.02", delay="0.1", side="under", location="inverter")
    result = judge(s, inverter=("0.03", "0.04"))
    assert result.comparison_pickup == D("-0.01") and result.witness is None
    assert result.status == CLEAR and result.required == 0


def test_a_valid_local_pickup_can_map_above_the_input_range():
    s = stage(pickup="2.99", location="inverter")
    result = judge(s, inverter=("-0.04", "-0.03"))
    assert result.comparison_pickup == D("3.02") and result.status == CLEAR


def test_missing_offset_does_not_give_a_local_pickup_target():
    result = judge(stage(pickup="1.15", location="inverter"))
    assert result.status == INSIDE
    assert not any("move the pickup" in fix.lower() for fix in result.fixes)
