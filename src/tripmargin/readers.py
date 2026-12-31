"""Read settings files. Each reader returns a Plant."""

from __future__ import annotations

import csv
import io
import json
import re
import shlex
from decimal import Decimal
from pathlib import Path

from .model import HIGH_SIDE, Plant, SettingsError, Stage, number, optional_number

STAGE_KEYS = {
    "name", "quantity", "side", "pickup", "delay_s", "action", "location", "window_s",
    "pickup_tolerance", "delay_tolerance_s", "enabled", "note",
}
PLANT_KEYS = {"name", "type", "voltage_offsets", "stages", "note"}
FORMATS = ("json", "csv", "dyr", "epri")


def read(path: str | Path, *, plant_type: str | None = None, format: str | None = None,
         high_side_buses: tuple[str, ...] = (), voltage_offsets: dict | None = None) -> Plant:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = path.read_text(encoding="latin-1")
    except OSError as error:
        raise SettingsError(f"can't open {path}: {error.strerror or error}") from None
    kind = format or guess_format(path, text)
    if kind == "json":
        plant = from_json(text, path.stem, plant_type)
    elif kind == "csv":
        plant = from_csv(text, path.stem, plant_type)
    elif kind == "dyr":
        plant = from_dyr(text, path.stem, plant_type, high_side_buses)
    elif kind == "epri":
        plant = from_epri(text, path.stem, plant_type)
    else:
        raise SettingsError(f"format should be one of {', '.join(FORMATS)}, not {kind!r}")
    if voltage_offsets:
        plant = Plant(plant.name, plant.type, plant.stages,
                      {**plant.voltage_offsets, **voltage_offsets}, plant.warnings)
    return plant


def guess_format(path: Path, text: str) -> str:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return "json"
    if suffix == ".dyr":
        return "dyr"
    if suffix == ".csv":
        return "epri" if _EPRI_LABEL.search(text) else "csv"
    raise SettingsError(f"can't tell what kind of file {path.name} is; name it with --format ({', '.join(FORMATS)})")


def _need_type(plant_type: str | None) -> str:
    if not plant_type:
        raise SettingsError("say what kind of plant this is with --type wind or --type other; the two have different tables")
    if not isinstance(plant_type, str):
        raise SettingsError("plant type should be 'wind' or 'other'")
    return plant_type


# --- this tool's own JSON and CSV ------------------------------------------------


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields: dict[str, object] = {}
    for key, value in pairs:
        if key in fields:
            raise SettingsError(f"the field {key!r} appears twice in the same object")
        fields[key] = value
    return fields


def from_json(text: str, name: str = "plant", plant_type: str | None = None) -> Plant:
    try:
        # Numbers stay as the text in the file, so 0.9 is exactly 0.9.
        data = json.loads(text, parse_float=str, parse_int=str, parse_constant=str, object_pairs_hook=_unique_fields)
    except json.JSONDecodeError as error:
        raise SettingsError(f"this isn't valid JSON: {error}") from None
    if not isinstance(data, dict):
        raise SettingsError("the file should hold one plant: {\"name\": …, \"type\": …, \"stages\": […]}")
    _known(data, PLANT_KEYS, "the plant")
    stages = data.get("stages")
    if not isinstance(stages, list):
        raise SettingsError("the plant needs a list called stages")
    offsets = data.get("voltage_offsets", {})
    if not isinstance(offsets, dict):
        raise SettingsError("voltage_offsets should map a location to [lowest, highest]")
    return Plant(
        str(data.get("name") or name),
        plant_type or _need_type(data.get("type")),
        tuple(_stage(row, i) for i, row in enumerate(stages, 1)),
        {str(k): offset_pair(v, str(k)) for k, v in offsets.items()},
    )


def offset_pair(value: object, place: str) -> tuple[Decimal, Decimal]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise SettingsError(f"voltage offset for {place!r} should be two numbers: [lowest, highest]")
    return number(value[0], f"voltage offset for {place!r}"), number(value[1], f"voltage offset for {place!r}")


def from_csv(text: str, name: str = "plant", plant_type: str | None = None) -> Plant:
    rows = csv.DictReader(io.StringIO(text))
    if not rows.fieldnames or "quantity" not in [f.strip() for f in rows.fieldnames if f]:
        raise SettingsError("the first line should name the columns: name,quantity,side,pickup,delay_s,…")
    seen: set[str] = set()
    for field in rows.fieldnames:
        key = field.strip()
        if not key or key in seen:
            raise SettingsError(f"the first line has a blank or repeated column name: {key!r}")
        seen.add(key)
    stages = []
    for i, row in enumerate(rows, 1):
        if None in row:
            raise SettingsError(f"line {rows.line_num} has more values than there are columns")
        clean = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        if any(clean.values()):
            stages.append(_stage({k: v for k, v in clean.items() if v}, i))
    return Plant(name, _need_type(plant_type), tuple(stages))


def _known(row: dict, allowed: set[str], where: str) -> None:
    unknown = sorted(set(row) - allowed)
    if unknown:
        raise SettingsError(f"{where} has a field I don't know: {', '.join(unknown)}. Known: {', '.join(sorted(allowed))}")


def _stage(row: object, i: int) -> Stage:
    if not isinstance(row, dict):
        raise SettingsError(f"stage {i} should be an object with name, quantity, pickup and delay_s")
    name = str(row.get("name") or f"stage {i}")
    _known(row, STAGE_KEYS, name)
    quantity = str(row.get("quantity", ""))
    side = row.get("side")
    if side is None:
        if quantity in ("voltage", "frequency"):
            raise SettingsError(f"{name}: say whether it acts 'over' or 'under' (side)")
        side = "over"
    if "delay_s" in row:
        delay = number(row["delay_s"], f"{name}: delay_s")
    elif quantity in ("rocof", "phase_jump", "deviation_count"):
        delay = Decimal(0)
    else:
        raise SettingsError(f"{name}: delay_s is missing; write 0 for a stage with no delay")
    return Stage(
        name=name,
        quantity=quantity,
        side=str(side),
        pickup=number(row.get("pickup"), f"{name}: pickup"),
        delay=delay,
        action=str(row.get("action", "trip")),
        location=str(row.get("location", HIGH_SIDE)),
        window=optional_number(row.get("window_s"), f"{name}: window_s"),
        pickup_tolerance=optional_number(row.get("pickup_tolerance"), f"{name}: pickup_tolerance") or Decimal(0),
        delay_tolerance=optional_number(row.get("delay_tolerance_s"), f"{name}: delay_tolerance_s") or Decimal(0),
        enabled=_yes_no(row.get("enabled", True), f"{name}: enabled"),
        note=str(row.get("note", "")),
    )


def _yes_no(value: object, what: str) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("true", "yes", "1", "on"):
        return True
    if text in ("false", "no", "0", "off"):
        return False
    raise SettingsError(f"{what} should be true or false, not {value!r}")


# --- PSS/E dynamics files ---------------------------------------------------------


def from_dyr(text: str, name: str = "plant", plant_type: str | None = None,
             high_side_buses: tuple[str, ...] = ()) -> Plant:
    """VTGTPAT and FRQTPAT generator trip relays from a PSS/E .dyr file.

    A record is: index, 'MODEL', measuring bus, generator bus, machine id,
    lower pickup, upper pickup, pickup delay (s), breaker time (s), then '/'.
    The breaker time isn't counted: the rule is about whether the plant decides
    to leave, and leaving it out never makes a setting look better than it is.
    """
    stages: list[Stage] = []
    for fields in _dyr_records(text):
        if len(fields) < 2 or fields[1].upper() not in ("VTGTPAT", "FRQTPAT"):
            continue
        model = fields[1].upper()
        if len(fields) != 9:
            raise SettingsError(f"{model} record {fields[0]} has {len(fields) - 2} values after its name; it should have 7")
        index, _, bus, generator, machine, low, high, delay, breaker = fields
        quantity = "voltage" if model == "VTGTPAT" else "frequency"
        label = f"{model} {index} (generator {generator}, machine {machine.strip()})"
        for side, pickup in (("under", low), ("over", high)):
            value = number(pickup, f"{label}: {side} pickup")
            if value <= 0 or (side == "over" and value >= 90) or (quantity == "voltage" and value > 3):
                continue  # a pickup no grid can reach is how this format switches a side off
            stages.append(Stage(
                name=f"{label} {side}",
                quantity=quantity,
                side=side,
                pickup=value,
                delay=number(delay, f"{label}: delay"),
                location=HIGH_SIDE if quantity == "frequency" or bus in high_side_buses else f"bus {bus}",
                note=f"breaker time {breaker} s, not counted",
            ))
    if not stages:
        raise SettingsError("found no VTGTPAT or FRQTPAT trip relays in this file; other relay models aren't read yet")
    return Plant(name, _need_type(plant_type), tuple(stages))


def _dyr_records(text: str):
    """Fields of each record. Records end at '/', and what follows it on the line is a comment."""
    pending = ""
    start = 0
    for line_no, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("//"):
            continue
        body, slash, _ = _split_outside_quotes(line)
        if not start and body.strip():
            start = line_no
        pending += " " + body
        if slash:
            if pending.strip():
                lexer = shlex.shlex(pending.replace(",", " "), posix=True)
                lexer.whitespace_split = True
                lexer.commenters = ""
                lexer.escape = ""
                try:
                    yield list(lexer)
                except ValueError as error:
                    raise SettingsError(f"can't read the record {pending.strip()[:60]!r}: {error}") from None
            pending = ""
            start = 0
    if start:
        raise SettingsError(f"the record starting on line {start} is missing its closing '/'")


def _split_outside_quotes(line: str) -> tuple[str, str, str]:
    quoted = False
    for i, char in enumerate(line):
        if char == "'":
            quoted = not quoted
        elif char == "/" and not quoted:
            return line[:i], "/", line[i + 1:]
    return line, "", ""


# --- EPRI's common file format for IEEE 1547 inverter settings ---------------------

_EPRI_LABEL = re.compile(r"\b([OU])([VF])(\d)_TRIP_([VFT])(?:-(AS|SS))?\b")


def from_epri(text: str, name: str = "inverter", plant_type: str | None = None) -> Plant:
    found: dict[tuple[str, str, str], dict[str, str]] = {}
    for row in csv.reader(io.StringIO(text)):
        for i, cell in enumerate(row):
            match = _EPRI_LABEL.fullmatch(cell.strip())
            if match:
                side, kind, stage, part, suffix = match.groups()
                if part not in (kind, "T"):
                    raise SettingsError(f"{cell.strip()} has the wrong pickup unit")
                key = "time" if part == "T" else "pickup"
                values = found.setdefault((side, kind, stage), {"suffix": suffix or ""})
                if values["suffix"] != (suffix or ""):
                    raise SettingsError(f"{side}{kind}{stage} mixes settings with different suffixes")
                if key in values:
                    raise SettingsError(f"{side}{kind}{stage} has more than one {key}")
                if i + 1 == len(row) or _EPRI_LABEL.fullmatch(row[i + 1].strip()):
                    raise SettingsError(f"{cell.strip()} has no value")
                values[key] = row[i + 1]
    if not found:
        raise SettingsError("found no trip settings such as UV1_TRIP_V in this file")
    stages = []
    for (side, kind, stage), values in sorted(found.items()):
        label = f"{side}{kind}{stage}"
        for part in ("pickup", "time"):
            if not values.get(part, "").strip():
                raise SettingsError(f"{label} has no {part}")
        stages.append(Stage(
            name=label,
            quantity="voltage" if kind == "V" else "frequency",
            side="over" if side == "O" else "under",
            pickup=number(values["pickup"], f"{label} pickup"),
            delay=number(values["time"], f"{label} time"),
            location="inverter" if kind == "V" else HIGH_SIDE,
        ))
    return Plant(name, _need_type(plant_type), tuple(stages), warnings=(
        "This format is for inverters on local distribution lines, set under IEEE 1547. "
        "PRC-029-2 covers plants connected at 60 kV or higher, so check that it applies.",
    ))
