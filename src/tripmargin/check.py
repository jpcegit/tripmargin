"""Compare each protection stage with the must-ride-through zone."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from . import rule
from .model import HIGH_SIDE, Plant, Stage, plain, seconds

INSIDE = "inside"
ON_LINE = "on_line"
UNSETTLED = "unsettled"
CLEAR = "clear"
OFF = "off"

# Worst first. The plant takes the worst status any stage has.
ORDER = (INSIDE, UNSETTLED, ON_LINE, CLEAR, OFF)
LABELS = {
    INSIDE: "INSIDE THE ZONE",
    ON_LINE: "ON THE LINE",
    UNSETTLED: "NOT SETTLED",
    CLEAR: "CLEAR",
    OFF: "SWITCHED OFF",
}


@dataclass(frozen=True)
class Reason:
    clause: str
    text: str


@dataclass
class Result:
    stage: Stage
    status: str
    reasons: list[Reason] = field(default_factory=list)
    example: str = ""
    fixes: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    required: Decimal | None = None       # seconds the rule asks for at this pickup
    delay_margin: Decimal | None = None   # set delay minus required seconds
    pickup_margin: Decimal | None = None  # distance to the zone; negative is inside
    witness: tuple[Decimal, Decimal] | None = None  # level, seconds of the example
    comparison_pickup: Decimal | None = None  # in the reference frame of the curve


@dataclass
class PlantResult:
    plant: Plant
    results: list[Result]

    @property
    def status(self) -> str:
        return min((r.status for r in self.results), key=ORDER.index)

    def count(self, status: str) -> int:
        return sum(r.status == status for r in self.results)


def check(plant: Plant) -> PlantResult:
    return PlantResult(plant, [check_stage(plant, stage) for stage in plant.stages])


def check_stage(plant: Plant, stage: Stage) -> Result:
    if not stage.enabled:
        return Result(stage, OFF, notes=["The settings say this stage is off, so it wasn't checked."])
    if stage.quantity in ("voltage", "volts_per_hertz"):
        return _with_location(plant, stage)
    if stage.quantity == "frequency":
        result = _curve_result(rule.FREQUENCY, stage)
        _frequency_measurement(stage, result)
        return result
    return {
        "rocof": _rocof,
        "phase_jump": _phase_jump,
        "deviation_count": _deviations,
    }[stage.quantity](stage)


def curve_for(plant: Plant, stage: Stage) -> rule.Curve:
    if stage.quantity == "frequency":
        return rule.FREQUENCY
    if stage.quantity == "volts_per_hertz":
        return rule.VOLTS_PER_HERTZ
    curve = rule.PLANT_TYPES[plant.type]
    return rule.blocking_curve(curve) if stage.action == "block" else curve


# --- voltage and volts per hertz ------------------------------------------------


def _with_location(plant: Plant, stage: Stage) -> Result:
    """The rule is written for the high side of the main power transformer."""
    curve = curve_for(plant, stage)
    if stage.location == HIGH_SIDE:
        result = _curve_result(curve, stage)
    elif stage.quantity == "voltage" and stage.location in plant.voltage_offsets:
        result = _moved_to_high_side(plant, curve, stage)
    else:
        result = _curve_result(curve, stage)
        _assumed_equal(stage, result)
    if stage.quantity == "voltage":
        _voltage_measurement(stage, result)
    return result


def _moved_to_high_side(plant: Plant, curve: rule.Curve, stage: Stage) -> Result:
    low, high = plant.voltage_offsets[stage.location]
    # The plant sees high side + offset, so its pickup sits at pickup - offset on
    # the high side. An undervoltage stage reaches furthest at the lowest offset,
    # an overvoltage stage at the highest.
    worst, best = (low, high) if stage.side == "under" else (high, low)

    def at(offset: Decimal) -> Result:
        return _curve_result(curve, stage, offset=offset)

    result = at(worst)
    moved = f"{plain(stage.pickup - high)} to {plain(stage.pickup - low)}" if low != high else plain(stage.pickup - low)
    result.notes.append(
        f"Set at {stage.location}. With the voltage difference you gave, that is "
        f"{moved} pu on the high side of the main transformer; the strictest of these was used."
    )
    if result.status == INSIDE and at(best).status != INSIDE:
        result.status = UNSETTLED
        result.reasons.append(
            Reason(curve.clause, "Inside the zone for part of the voltage difference you gave, and not for all of it.")
        )
    return result


def _assumed_equal(stage: Stage, result: Result) -> None:
    margin = result.pickup_margin
    where = f"Set at {stage.location}, but the rule is written for the high side of the main transformer."
    if result.status == INSIDE:
        extra = "" if margin is None else f" It would take a difference of more than {plain(abs(margin))} pu to change this answer."
        result.notes.append(f"{where} This assumes the two voltages are equal.{extra}")
        return
    if result.status == ON_LINE or margin is None:
        result.notes.append(f"{where} This assumes the two voltages are equal; any difference the wrong way puts it inside.")
    else:
        result.notes.append(
            f"{where} It stays clear only while the two voltages differ by less than {plain(margin)} pu the wrong way."
        )
    result.status = UNSETTLED
    result.fixes.append(
        f"Give the voltage difference between {stage.location} and the high side (voltage_offsets) to settle this."
    )


def _voltage_measurement(stage: Stage, result: Result) -> None:
    """Attachment 1 item 10: no instantaneous trip on less than one cycle of filtering."""
    clause = "Attachment 1, item 10"
    if stage.action == "block" or stage.delay >= rule.ONE_CYCLE:
        if stage.window is not None and stage.window < rule.ONE_CYCLE:
            result.notes.append(
                "It measures over less than one cycle. The rule bars that for instantaneous trips; "
                "this stage has a delay, so check with whoever audits you how they read it."
            )
        return
    if stage.window is None:
        result.reasons.append(Reason(
            clause,
            "It trips in less than one cycle, which is only allowed if the voltage is filtered over "
            "at least one cycle (16.6 ms). The settings don't say how it is measured.",
        ))
        result.fixes.append("Find out the measuring window and add it as window_s.")
        if result.status != INSIDE:
            result.status = UNSETTLED
    elif stage.window < rule.ONE_CYCLE:
        result.reasons.append(Reason(
            clause,
            f"It trips in less than one cycle on a voltage measured over {seconds(stage.window) if stage.window else 'a single point'}. "
            "Instantaneous trips need at least one cycle (16.6 ms) of filtering.",
        ))
        result.status = INSIDE
        result.fixes.append("Filter the voltage over at least one cycle (16.6 ms) before this trip.")
        if not result.example:
            result.example = "A spike shorter than one cycle, such as one from a capacitor switching, can trip it."


# --- frequency ------------------------------------------------------------------


def _frequency_measurement(stage: Stage, result: Result) -> None:
    """Attachment 2 items 2 and 3."""
    clause = "Attachment 2, item 3"
    if stage.window is None:
        if stage.delay < rule.FREQUENCY_WINDOW_USUAL:
            result.reasons.append(Reason(
                clause,
                "It trips in under three cycles and the settings don't say how frequency is measured. "
                "Settings may not rest on an instantaneous or single-point measurement.",
            ))
            result.fixes.append("Find out the measuring window and add it as window_s.")
            if result.status != INSIDE:
                result.status = UNSETTLED
        else:
            result.notes.append("The settings don't say over how long frequency is measured. The rule bars single-point measurement.")
    elif stage.window == 0:
        result.reasons.append(Reason(clause, "It uses an instantaneous or single-point frequency, which the rule doesn't allow for settings."))
        result.status = INSIDE
        result.fixes.append("Measure frequency over a window; the rule gives 3 to 6 cycles (50 to 100 ms) as typical.")
        if not result.example:
            result.example = "A sudden shift in the voltage wave during a fault can look like a frequency far from 60 Hz and trip it."
    elif stage.window < rule.FREQUENCY_WINDOW_USUAL:
        result.notes.append(
            f"It measures over {seconds(stage.window)}, shorter than the 3 to 6 cycles (50 to 100 ms) the rule calls typical."
        )


# --- the shared comparison ------------------------------------------------------


def _curve_result(curve: rule.Curve, stage: Stage, *, offset: Decimal | None = None) -> Result:
    # Keep the original relay setting. Only the comparison and witness use the high side.
    pickup = stage.pickup if offset is None else stage.pickup - offset
    under = stage.side == "under"
    required = curve.longest_required(pickup, stage.side)
    limit = curve.limit_for_delay(stage.delay, stage.side)
    pickup_margin = (limit - pickup) if under else (pickup - limit)
    delay_margin = stage.delay - required
    result = Result(stage, CLEAR, required=required, delay_margin=delay_margin, pickup_margin=pickup_margin,
                    comparison_pickup=pickup)
    verb = "stop feeding current" if stage.action == "block" else "trip"

    if stage.delay < required:
        result.status = INSIDE
        level, span = _witness(curve, pickup, stage.side)
        result.witness = (level, span)
        must = "with no time limit" if required == rule.CONTINUOUS else f"for {seconds(required)}"
        beyond = "just below" if under else "just above"
        where = " on the high side" if offset is not None else ""
        result.reasons.append(Reason(
            curve.clause,
            f"At {beyond} {plain(pickup)} {curve.unit}{where} the plant must stay on {must}. "
            f"This stage would {verb} {_after(stage.delay)}.",
        ))
        held = "for good" if span == rule.CONTINUOUS else f"for {seconds(span)}"
        result.example = (
            f"{stage.quantity.replace('_', ' ').capitalize()}{where} held at {plain(level)} {curve.unit} {held}: "
            f"the rule says stay on, and this stage would {verb} {_after(stage.delay)}."
        )
        if required != rule.CONTINUOUS:
            result.fixes.append(f"Raise the delay above {seconds(required)}.")
        if offset is not None:
            boundary = limit + offset
            if limit > 0 and boundary > 0:
                result.fixes.append(
                    f"At this delay the calculated boundary at {stage.location} is {plain(boundary)} pu "
                    f"({plain(limit)} pu on the high side). Check the offset and tolerances before changing settings."
                )
        elif limit > 0 and (stage.location == HIGH_SIDE or stage.quantity == "frequency"):
            way = "or lower" if under else "or higher"
            lead = "Or keep the delay and move" if result.fixes else "Move"
            result.fixes.append(f"{lead} the pickup to {plain(limit)} {curve.unit} {way}.")
        return result

    on_pickup = pickup_margin <= stage.pickup_tolerance
    on_delay = required > 0 and delay_margin <= stage.delay_tolerance
    moved = pickup + stage.pickup_tolerance if under else pickup - stage.pickup_tolerance
    both = max(stage.delay - stage.delay_tolerance, Decimal(0)) < curve.longest_required(moved, stage.side)
    if on_pickup or on_delay or both:
        result.status = ON_LINE
        which = []
        if on_pickup:
            which.append(
                "its pickup sits exactly on the edge" if pickup_margin == 0
                else f"its pickup is only {plain(pickup_margin)} {curve.unit} from it"
            )
        if on_delay:
            which.append(
                f"its delay is exactly the {seconds(required)} required" if delay_margin == 0
                else f"its delay is only {plain(delay_margin)} s longer than the {seconds(required)} required"
            )
        if not which:
            which.append("its pickup and delay errors together reach the zone")
        result.reasons.append(Reason(
            curve.clause,
            f"Not inside the zone as written, but {' and '.join(which)}. "
            "Ordinary measuring error could put it inside.",
        ))
    if required > 0:
        total = sum((b.seconds for b in curve.tripped_bands(pickup, stage.side)), Decimal(0))
        if stage.delay < total and stage.quantity == "voltage":
            result.notes.append(
                "If the voltage moves between bands, time is counted band by band (Attachment 1, item 7). "
                f"Read that strictly, only a delay above {seconds(total)} covers every such case."
            )
    return result


def _after(delay: Decimal) -> str:
    return "straight away" if delay == 0 else f"after {seconds(delay)}"


def _witness(curve: rule.Curve, pickup: Decimal, side: str) -> tuple[Decimal, Decimal]:
    """A level and length the rule says to ride through and this stage would not."""
    bands = curve.tripped_bands(pickup, side)
    band = max(bands, key=lambda b: b.seconds)
    if side == "under":
        low, high = band.low, min(band.high, pickup)
    else:
        low, high = max(band.low, pickup), band.high
    level = (low + high) / 2
    for places in ("0.01", "0.001", "0.0001", "0.00001"):
        for rounding in (ROUND_FLOOR, ROUND_CEILING):
            short = level.quantize(Decimal(places), rounding=rounding)
            if low < short < high:
                return short, band.seconds
    return level, band.seconds


# --- the quantities with one limit instead of a curve ----------------------------


def _rocof(stage: Stage) -> Result:
    clause = "Requirement R3"
    margin = stage.pickup - rule.ROCOF_LIMIT
    result = Result(stage, CLEAR, pickup_margin=margin)
    faults = (
        "The 5 Hz/s limit doesn't count during a fault or while it clears, so this stage must also "
        "be blocked then. The settings can't show that."
    )
    if margin < 0:
        result.status = INSIDE
        result.reasons.append(Reason(clause, f"The plant must ride through up to 5 Hz/s. This stage trips above {plain(stage.pickup)} Hz/s."))
        result.example = f"Frequency changing at {plain((stage.pickup + rule.ROCOF_LIMIT) / 2)} Hz/s: the rule says stay on, and this stage would trip."
        result.fixes.append("Raise the pickup above 5 Hz/s, or switch the stage off.")
    elif stage.window is None or stage.window < rule.ROCOF_WINDOW:
        result.status = UNSETTLED
        how = "doesn't say over how long it averages" if stage.window is None else f"averages over {seconds(stage.window)}"
        result.reasons.append(Reason(clause, f"The 5 Hz/s limit is an average over at least 0.1 s, and this stage {how}. A shorter average can show more than 5 Hz/s when the true rate is less."))
        result.fixes.append("Average over at least 0.1 s.")
    elif margin <= stage.pickup_tolerance:
        result.status = ON_LINE
        result.reasons.append(Reason(clause, "Not inside the zone as written, but its pickup is within measuring error of 5 Hz/s."))
    if result.status in (CLEAR, ON_LINE):
        result.status = UNSETTLED
        result.reasons.append(Reason(clause, faults))
    return result


def _phase_jump(stage: Stage) -> Result:
    clause = "Requirement R1, phase angle exception"
    result = Result(stage, UNSETTLED, pickup_margin=stage.pickup - rule.PHASE_JUMP_LIMIT)
    if stage.pickup < rule.PHASE_JUMP_LIMIT:
        result.status = INSIDE
        result.reasons.append(Reason(clause, f"The rule only excuses a trip on a jump of more than 25° that wasn't caused by a fault. This stage trips above {plain(stage.pickup)}°."))
        result.example = f"A fault or a switched line shifts the voltage angle by {plain((stage.pickup + rule.PHASE_JUMP_LIMIT) / 2)}°: the rule says stay on, and this stage would trip."
        result.fixes.append("Switch the stage off, or raise it above 25° and stop it acting on faults.")
    else:
        result.reasons.append(Reason(clause, "Above 25° the rule excuses a trip only when no fault caused the jump. The settings can't show whether this stage tells the two apart."))
        result.fixes.append("Confirm that this stage can't act on a jump caused by a fault.")
    return result


def _deviations(stage: Stage) -> Result:
    clause = "Attachment 1, item 9"
    allowed = rule.DEVIATIONS_LIMIT + 1
    result = Result(stage, CLEAR, pickup_margin=stage.pickup - allowed)
    if stage.pickup < allowed:
        result.status = INSIDE
        result.reasons.append(Reason(clause, f"The plant may trip only for more than four voltage deviations within 10 s. This stage trips on number {plain(stage.pickup)}."))
        result.example = f"{plain(stage.pickup)} short dips within 10 s: the rule says stay on, and this stage would trip."
        result.fixes.append("Let at least five deviations count before it trips.")
    elif stage.window is None:
        result.status = UNSETTLED
        result.reasons.append(Reason(clause, "The settings don't say over how many seconds deviations are counted. The rule counts within 10 s."))
        result.fixes.append("Add the counting period as window_s.")
    elif stage.window > rule.DEVIATIONS_WINDOW:
        result.status = INSIDE
        result.reasons.append(Reason(clause, f"It counts over {seconds(stage.window)}. The rule excuses a trip only for deviations within 10 s."))
        result.example = f"{plain(stage.pickup)} dips spread over {seconds(stage.window)}: the rule says stay on, and this stage would trip."
        result.fixes.append("Count over 10 s or less.")
    return result
