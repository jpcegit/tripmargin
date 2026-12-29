"""What a plant's protection settings look like to the checker."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from .rule import PLANT_TYPE_HELP, PLANT_TYPES

QUANTITIES = {
    "voltage": "pu",
    "frequency": "Hz",
    "volts_per_hertz": "pu",
    "rocof": "Hz/s",
    "phase_jump": "degrees",
    "deviation_count": "deviations",
}
TWO_SIDED = ("voltage", "frequency")
ACTIONS = ("trip", "block")
HIGH_SIDE = "high_side"


class SettingsError(ValueError):
    """The settings can't be read as written. The message says what to fix."""


def number(value: object, what: str) -> Decimal:
    """An exact decimal, so that 1.1 means 1.1 and not 1.100000000000000088."""
    if isinstance(value, bool) or value is None:
        raise SettingsError(f"{what} should be a number, not {value!r}")
    try:
        result = Decimal(str(value).strip())
    except InvalidOperation:
        raise SettingsError(f"{what} should be a number, not {value!r}") from None
    if not result.is_finite():
        raise SettingsError(f"{what} should be a finite number, not {value!r}")
    return result


def optional_number(value: object, what: str) -> Decimal | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return number(value, what)


@dataclass(frozen=True)
class Stage:
    """One protection stage: it operates when the quantity passes ``pickup``
    and stays there for ``delay`` seconds."""

    name: str
    quantity: str
    pickup: Decimal
    delay: Decimal
    side: str = "over"
    action: str = "trip"
    location: str = HIGH_SIDE
    window: Decimal | None = None
    pickup_tolerance: Decimal = Decimal(0)
    delay_tolerance: Decimal = Decimal(0)
    enabled: bool = True
    note: str = ""

    def __post_init__(self) -> None:
        def bad(message: str) -> SettingsError:
            return SettingsError(f"{self.name}: {message}")

        if self.quantity not in QUANTITIES:
            raise bad(f"quantity should be one of {', '.join(QUANTITIES)}, not {self.quantity!r}")
        if self.side not in ("over", "under"):
            raise bad(f"side should be 'over' or 'under', not {self.side!r}")
        if self.side == "under" and self.quantity not in TWO_SIDED:
            raise bad(f"{self.quantity} only has an 'over' side")
        if self.action not in ACTIONS:
            raise bad(f"action should be 'trip' or 'block', not {self.action!r}")
        if self.action == "block" and self.quantity != "voltage":
            raise bad("'block' (momentary cessation) is only checked for voltage")
        if self.pickup <= 0:
            raise bad("pickup should be above zero")
        if self.delay < 0:
            raise bad("delay can't be negative")
        if self.window is not None and self.window < 0:
            raise bad("window can't be negative")
        if self.pickup_tolerance < 0 or self.delay_tolerance < 0:
            raise bad("a tolerance can't be negative")
        # The commonest slips are a percentage, volts, or milliseconds typed as
        # seconds. The first two can be seen; the third can't, so it is only
        # described in the README.
        if self.quantity in ("voltage", "volts_per_hertz") and self.pickup > 3:
            raise bad(
                f"pickup {self.pickup} looks like volts or a percentage; "
                "write it in per unit (1.10, not 110)"
            )
        if self.quantity == "frequency" and not 40 <= self.pickup <= 80:
            raise bad(f"pickup {self.pickup} isn't a frequency in Hz near 60")
        if self.quantity == "deviation_count" and self.pickup != self.pickup.to_integral_value():
            raise bad("a deviation count should be a whole number")

    @property
    def unit(self) -> str:
        return QUANTITIES[self.quantity]

    @property
    def setting(self) -> str:
        """The setting in words, such as 'under 0.90 pu for 5 s'."""
        unit = "°" if self.quantity == "phase_jump" else f" {self.unit}"
        if self.quantity == "deviation_count":
            window = "" if self.window is None else f" within {plain(self.window)} s"
            return f"on deviation number {plain(self.pickup)}{window}"
        if self.quantity == "phase_jump" and self.delay == 0:
            return f"{self.side} {plain(self.pickup)}{unit}"
        held = "with no delay" if self.delay == 0 else f"for {seconds(self.delay)}"
        return f"{self.side} {plain(self.pickup)}{unit} {held}"


@dataclass(frozen=True)
class Plant:
    name: str
    type: str
    stages: tuple[Stage, ...]
    # location -> (lowest, highest) of [voltage there minus high side voltage], pu
    voltage_offsets: dict[str, tuple[Decimal, Decimal]] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.type not in PLANT_TYPES:
            raise SettingsError(f"plant type should be {PLANT_TYPE_HELP}. It says {self.type!r}")
        if not self.stages:
            raise SettingsError("there are no protection stages to check")
        for place, (low, high) in self.voltage_offsets.items():
            if low > high:
                raise SettingsError(f"voltage offset for {place!r}: the lower number goes first")
            if max(abs(low), abs(high)) > Decimal("0.5"):
                raise SettingsError(f"voltage offset for {place!r} is above 0.5 pu; write it in per unit")


def plain(value: Decimal) -> str:
    """A decimal without exponent or trailing zeros."""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def seconds(value: Decimal) -> str:
    if value == Decimal("Infinity"):
        return "any length of time"
    if 0 < value < Decimal("0.1"):
        return f"{plain(value * 1000)} ms"
    return f"{plain(value)} s"
