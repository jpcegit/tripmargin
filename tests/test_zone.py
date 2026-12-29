"""The checker against a second, separately written statement of the rule.

``must_stay_on`` below is typed straight from the tables in PRC-029-2 as a list
of if-statements. It shares no code with tripmargin.rule. The tests search for a
disturbance the rule says to ride through and the setting would not, and ask
whether tripmargin says the same.
"""

from decimal import Decimal as D

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tripmargin import CLEAR, INSIDE, ON_LINE, Plant, Stage, check_stage

FOREVER = float("inf")


def table_1(v):
    if v > 1.20: return 0            # noqa: E701
    if v >= 1.10: return 1.0         # noqa: E701
    if v > 1.05: return 1800         # noqa: E701
    if v >= 0.90: return FOREVER     # noqa: E701
    if v < 0.10: return 0.16         # noqa: E701
    if v < 0.25: return 0.16         # noqa: E701
    if v < 0.50: return 1.20         # noqa: E701
    if v < 0.70: return 2.50         # noqa: E701
    return 3.00


def table_2(v):
    if v > 1.20: return 0            # noqa: E701
    if v > 1.10: return 1.0          # noqa: E701
    if v > 1.05: return 1800         # noqa: E701
    if v >= 0.90: return FOREVER     # noqa: E701
    if v < 0.10: return 0.32         # noqa: E701
    if v < 0.25: return 0.32         # noqa: E701
    if v < 0.50: return 1.20         # noqa: E701
    if v < 0.70: return 3.00         # noqa: E701
    return 6.00


def table_3(f):
    if f > 61.8: return 0            # noqa: E701
    if f > 61.2: return 299          # noqa: E701
    if f >= 58.8: return FOREVER     # noqa: E701
    if f >= 57.0: return 299         # noqa: E701
    return 0


def volts_per_hertz(x):
    """The longest must-stay time over every voltage and frequency giving x."""
    exception = 2 if x > 1.18 else 45 if x > 1.1 else FOREVER
    best = 0
    for step in range(5700, 6181):
        f = step / 100
        best = max(best, min(exception, table_2(round(x * f / 60, 9)), table_3(f)))
    return best


VOLTS = [i / 1000 + 0.0005 for i in range(0, 1500)]
HERTZ = [55 + i / 100 + 0.005 for i in range(0, 900)]


def found_problem(must_stay_on, levels, side, pickup, delay):
    """True if some level past the pickup must be ridden through beyond the delay."""
    past = [x for x in levels if (x < pickup if side == "under" else x > pickup)]
    return any(must_stay_on(x) > delay for x in past)


def result(quantity, side, pickup, delay, type="other", window="0.1"):
    stage = Stage("s", quantity, D(str(pickup)), D(str(delay)), side=side, window=D(window))
    return check_stage(Plant("p", type, (stage,)), stage)


delays = st.one_of(
    st.sampled_from([0.02, 0.16, 0.32, 1.0, 1.2, 2.5, 3.0, 6.0, 299, 1800]),
    st.integers(17, 400_000).map(lambda n: n / 1000),
)


@settings(max_examples=600, deadline=None)
@given(st.sampled_from(["wind", "other"]), st.sampled_from(["under", "over"]), st.integers(1, 1450), delays)
def test_voltage_matches_the_tables(type, side, pickup, delay):
    pickup /= 1000
    table = table_1 if type == "wind" else table_2
    r = result("voltage", side, pickup, delay, type)
    assert (r.status == INSIDE) == found_problem(table, VOLTS, side, pickup, delay)


@settings(max_examples=400, deadline=None)
@given(st.sampled_from(["under", "over"]), st.integers(5510, 6390), delays)
def test_frequency_matches_the_table(side, pickup, delay):
    pickup /= 100
    r = result("frequency", side, pickup, max(delay, 0.05))
    assert (r.status == INSIDE) == found_problem(table_3, HERTZ, side, pickup, max(delay, 0.05))


@settings(max_examples=60, deadline=None)
@given(st.integers(1000, 1350), st.sampled_from([0, 0.5, 1.0, 2, 44, 45, 100, 1799, 1800]))
def test_volts_per_hertz_matches_every_mix(pickup, delay):
    pickup /= 1000
    r = result("volts_per_hertz", "over", pickup, delay)
    levels = [x for x in (1 + i / 1000 + 0.0005 for i in range(0, 400))]
    assert (r.status == INSIDE) == found_problem(volts_per_hertz, levels, "over", pickup, delay)


@settings(max_examples=400, deadline=None)
@given(st.sampled_from(["wind", "other"]), st.sampled_from(["under", "over"]), st.integers(1, 1450), delays)
def test_the_example_really_is_an_example(type, side, pickup, delay):
    pickup /= 1000
    r = result("voltage", side, pickup, delay, type)
    if r.status != INSIDE:
        assert r.witness is None
        return
    level, held = float(r.witness[0]), float(r.witness[1])
    assert level < pickup if side == "under" else level > pickup  # the stage picks up
    assert held > delay                                            # and has time to act
    assert (table_1 if type == "wind" else table_2)(level) >= held  # while the rule says stay


@settings(max_examples=400, deadline=None)
@given(st.sampled_from(["wind", "other"]), st.sampled_from(["under", "over"]), st.integers(1, 1450), delays)
def test_the_suggested_pickup_and_delay_do_clear_it(type, side, pickup, delay):
    r = result("voltage", side, pickup / 1000, delay, type)
    if r.status != INSIDE:
        return
    limit = D(str(pickup)) / 1000 + (r.pickup_margin if side == "under" else -r.pickup_margin)
    if limit > 0:
        assert result("voltage", side, limit, delay, type).status != INSIDE
    if r.required != D("Infinity"):
        assert result("voltage", side, pickup / 1000, r.required, type).status != INSIDE


@pytest.mark.parametrize("type,side,pickup,delay,expected", [
    # Worked by hand from Table 2.
    ("other", "under", "0.90", "6.0", ON_LINE),   # both on the edge
    ("other", "under", "0.90", "5.9", INSIDE),
    ("other", "under", "0.88", "6.1", CLEAR),
    ("other", "under", "0.91", "9999", INSIDE),   # reaches 0.90 to 1.05, which has no time limit
    ("other", "under", "0.70", "3.1", ON_LINE),   # pickup on the edge of the 6 s band
    ("other", "under", "0.69", "3.1", CLEAR),
    ("other", "under", "0.05", "0.16", INSIDE),
    ("wind", "under", "0.05", "0.17", CLEAR),     # Table 1 asks for 0.16 s
    ("other", "over", "1.20", "0.02", ON_LINE),
    ("other", "over", "1.21", "0.02", CLEAR),
    ("other", "over", "1.19", "0.99", INSIDE),
    ("other", "over", "1.15", "1.01", CLEAR),
    ("other", "over", "1.10", "1.01", ON_LINE),
    ("other", "over", "1.09", "1799", INSIDE),
    ("wind", "under", "0.88", "3.1", CLEAR),
    ("other", "under", "0.88", "3.1", INSIDE),    # the same setting, solar
])
def test_by_hand(type, side, pickup, delay, expected):
    assert result("voltage", side, pickup, delay, type).status == expected


@pytest.mark.parametrize("side,pickup,delay,expected", [
    ("under", "57.0", "0.1", ON_LINE),
    ("under", "56.9", "0.1", CLEAR),
    ("under", "57.1", "298", INSIDE),
    ("under", "57.1", "300", CLEAR),
    ("under", "58.9", "9999", INSIDE),
    ("over", "61.8", "0.1", ON_LINE),
    ("over", "61.7", "300", CLEAR),
    ("over", "61.1", "9999", INSIDE),
])
def test_frequency_by_hand(side, pickup, delay, expected):
    assert result("frequency", side, pickup, delay).status == expected
