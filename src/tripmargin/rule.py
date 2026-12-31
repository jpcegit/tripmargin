"""The must-ride-through zone of NERC PRC-029-2, written as data.

Every number here comes from Attachment 1 (voltage, Tables 1 and 2),
Attachment 2 (frequency, Table 3), Requirement R1 (volts per hertz and phase
jump exceptions) or Requirement R3 (rate of change of frequency) of

https://www.nerc.com/globalassets/standards/reliability-standards/prc/prc-029-2.pdf

A band says: while the quantity is between ``low`` and ``high``, the plant must
stay connected for at least ``seconds``. ``CONTINUOUS`` means there is no time
after which it may trip. Zero means it may trip straight away.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise

CONTINUOUS = Decimal("Infinity")
MAY_TRIP = Decimal(0)

# One cycle at 60 Hz. Attachment 1 item 10 prints it as 16.6 ms, so a filter
# described as "16.6 ms" has to count as one full cycle.
ONE_CYCLE = Decimal("0.0166")
FREQUENCY_WINDOW_USUAL = Decimal("0.05")  # three cycles; Attachment 2 item 2
STANDARD_URL = (
    "https://www.nerc.com/globalassets/standards/"
    "reliability-standards/prc/prc-029-2.pdf"
)


@dataclass(frozen=True)
class Band:
    low: Decimal
    high: Decimal
    seconds: Decimal
    region: str

    @property
    def continuous(self) -> bool:
        return self.seconds == CONTINUOUS


@dataclass(frozen=True)
class Curve:
    """Bands of one quantity in rising order, with no gaps."""

    name: str
    clause: str
    unit: str
    bands: tuple[Band, ...]

    def __post_init__(self) -> None:
        for below, above in pairwise(self.bands):
            if below.high != above.low:
                raise ValueError(f"{self.name}: gap between bands at {below.high}")

    def tripped_bands(self, pickup: Decimal, side: str) -> list[Band]:
        """The bands a stage with this pickup reaches into.

        ``side`` is "under" (operates below the pickup) or "over" (above it).
        A pickup that sits exactly on a band edge reaches only the band beyond it.
        """
        if side == "under":
            return [b for b in self.bands if b.low < pickup]
        if side == "over":
            return [b for b in self.bands if b.high > pickup]
        raise ValueError(f"side must be 'under' or 'over', not {side!r}")

    def longest_required(self, pickup: Decimal, side: str) -> Decimal:
        # An offset can move an under-pickup to or below zero, outside every band.
        return max((b.seconds for b in self.tripped_bands(pickup, side)), default=MAY_TRIP)

    def limit_for_delay(self, delay: Decimal, side: str) -> Decimal:
        """The pickup nearest to normal that this delay allows."""
        if side == "under":
            for band in self.bands:
                if band.seconds > delay:
                    return band.low
        else:
            for band in reversed(self.bands):
                if band.seconds > delay:
                    return band.high
        raise AssertionError("every curve has a continuous band")

    def at(self, value: Decimal) -> Band:
        """The band holding ``value``; an edge belongs to the longer requirement."""
        found = [b for b in self.bands if b.low <= value <= b.high]
        return max(found, key=lambda b: b.seconds)


def _curve(name: str, clause: str, unit: str, *rows: tuple[str, str, object, str]) -> Curve:
    return Curve(
        name,
        clause,
        unit,
        tuple(Band(Decimal(a), Decimal(b), Decimal(str(s)), r) for a, b, s, r in rows),
    )


TABLE_1 = _curve(
    "Table 1 (wind)", "Attachment 1, Table 1", "pu",
    ("0", "0.10", "0.16", "permissive"),
    ("0.10", "0.25", "0.16", "mandatory"),
    ("0.25", "0.50", "1.20", "mandatory"),
    ("0.50", "0.70", "2.50", "mandatory"),
    ("0.70", "0.90", "3.00", "mandatory"),
    ("0.90", "1.05", "Infinity", "continuous"),
    ("1.05", "1.10", "1800", "continuous"),
    ("1.10", "1.20", "1.0", "mandatory"),
    ("1.20", "Infinity", "0", "may trip"),
)

TABLE_2 = _curve(
    "Table 2 (solar, battery and all others)", "Attachment 1, Table 2", "pu",
    ("0", "0.10", "0.32", "permissive"),
    ("0.10", "0.25", "0.32", "mandatory"),
    ("0.25", "0.50", "1.20", "mandatory"),
    ("0.50", "0.70", "3.00", "mandatory"),
    ("0.70", "0.90", "6.00", "mandatory"),
    ("0.90", "1.05", "Infinity", "continuous"),
    ("1.05", "1.10", "1800", "continuous"),
    ("1.10", "1.20", "1.0", "mandatory"),
    ("1.20", "Infinity", "0", "may trip"),
)

FREQUENCY = _curve(
    "Table 3 (frequency)", "Attachment 2, Table 3", "Hz",
    ("0", "57.0", "0", "may trip"),
    ("57.0", "58.8", "299", "must ride through"),
    ("58.8", "61.2", "Infinity", "continuous"),
    ("61.2", "61.8", "299", "must ride through"),
    ("61.8", "Infinity", "0", "may trip"),
)

# Volts per hertz has no table of its own. A trip is allowed when any one of these
# is true: the voltage table allows it, the frequency table allows it, or the
# volts per hertz exception in Requirement R1 applies (above 1.1 pu for longer
# than 45 s, or above 1.18 pu for longer than 2 s). The bands below are the
# longest time the plant must stay on at each volts per hertz value, over every
# mix of voltage and frequency that gives it. docs/how-it-decides.md works them
# through, and the tests rebuild them by brute force.
_LOWEST_CONTINUOUS_HZ = Decimal("58.8") / 60
_LOWEST_HZ = Decimal("57.0") / 60
VOLTS_PER_HERTZ = _curve(
    "volts per hertz", "Requirement R1 exception with Tables 1 to 3", "pu",
    ("0", str(Decimal("1.05") / _LOWEST_CONTINUOUS_HZ), "Infinity", "continuous"),
    (str(Decimal("1.05") / _LOWEST_CONTINUOUS_HZ), "1.1", "1800", "continuous"),
    ("1.1", str(Decimal("1.10") / _LOWEST_HZ), "45", "exception after 45 s"),
    (str(Decimal("1.10") / _LOWEST_HZ), str(Decimal("1.20") / _LOWEST_HZ), "1.0", "mandatory"),
    (str(Decimal("1.20") / _LOWEST_HZ), "Infinity", "0", "may trip"),
)

ROCOF_LIMIT = Decimal(5)          # Hz per second, Requirement R3
ROCOF_WINDOW = Decimal("0.1")     # seconds, Requirement R3
PHASE_JUMP_LIMIT = Decimal(25)    # electrical degrees, Requirement R1
DEVIATIONS_LIMIT = Decimal(4)     # Attachment 1 item 9: may trip for MORE than four
DEVIATIONS_WINDOW = Decimal(10)   # seconds

PLANT_TYPES = {
    "wind": TABLE_1,
    "other": TABLE_2,
}

PLANT_TYPE_HELP = (
    "'wind' for type 3 or type 4 wind plants, alone or in a hybrid plant, connected "
    "by AC lines (Table 1); 'other' for solar, batteries, and wind on a dedicated "
    "VSC-HVDC link (Table 2)"
)


def blocking_curve(curve: Curve) -> Curve:
    """The zone for current blocking (momentary cessation) instead of tripping.

    Requirement R2 part 2.3 lets a plant block current in the permissive region
    (below 0.10 pu) when needed to avoid tripping. Everywhere else in the
    must-ride-through zone it has to keep exchanging current.
    """
    return Curve(
        curve.name,
        curve.clause + " with Requirement R2",
        curve.unit,
        tuple(
            Band(b.low, b.high, MAY_TRIP, b.region) if b.region == "permissive" else b
            for b in curve.bands
        ),
    )
