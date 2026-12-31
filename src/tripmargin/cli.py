"""Command line."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, rule
from .check import INSIDE, OFF, ON_LINE, UNSETTLED, check
from .model import SettingsError, number, plain, seconds
from .readers import FORMATS, read
from .report import as_html, as_json, as_text

EXIT_CODES = """exit codes:
  0  every setting is clear, or on the edge of the zone
  1  at least one setting reaches into the zone the plant must ride through
  2  the file or the command can't be read
  3  nothing is inside, but at least one setting needs more information
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tripmargin",
        description="Check a solar, battery or wind plant's protection settings against the "
        "ride-through zone of NERC PRC-029-2.",
        epilog=EXIT_CODES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("check", help="check a settings file", epilog=EXIT_CODES,
                              formatter_class=argparse.RawDescriptionHelpFormatter)
    run.add_argument("file", type=Path)
    run.add_argument("--type", choices=sorted(rule.PLANT_TYPES), help=rule.PLANT_TYPE_HELP)
    run.add_argument("--format", choices=FORMATS, help="kind of settings file (default: worked out from the name)")
    run.add_argument("--report", choices=("text", "html", "json"), default="text")
    run.add_argument("-o", "--output", type=Path, help="write the report here instead of the screen")
    run.add_argument("--high-side-bus", action="append", default=[], metavar="BUS",
                     help="for .dyr files: this bus is the high side of the main transformer (repeatable)")
    run.add_argument("--voltage-offset", action="append", default=[], metavar="PLACE=LOW,HIGH",
                     help="voltage at PLACE minus the high side voltage, in per unit, lowest and highest (repeatable)")
    run.add_argument("--strict", action="store_true", help="also exit 1 when a setting is on the edge")

    zone = commands.add_parser("zone", help="print the zone the plant must ride through")
    zone.add_argument("--type", choices=sorted(rule.PLANT_TYPES), required=True, help=rule.PLANT_TYPE_HELP)

    args = parser.parse_args(argv)
    if args.command == "zone":
        print(zone_text(args.type), end="")
        return 0
    try:
        offsets = {}
        for text in args.voltage_offset:
            place, pair = _offset(text)
            if place in offsets:
                raise SettingsError(f"more than one --voltage-offset for {place!r}")
            offsets[place] = pair
        plant = read(args.file, plant_type=args.type, format=args.format,
                     high_side_buses=tuple(args.high_side_bus),
                     voltage_offsets=offsets)
        outcome = check(plant)
    except SettingsError as error:
        print(f"tripmargin: {error}", file=sys.stderr)
        return 2
    text = {"text": as_text, "html": as_html, "json": as_json}[args.report](outcome)
    if args.output:
        try:
            args.output.write_text(text, encoding="utf-8")
        except OSError as error:
            print(f"tripmargin: can't write {args.output}: {error.strerror or error}", file=sys.stderr)
            return 2
        print(f"Report written to {args.output}")
    else:
        sys.stdout.write(text)
    if outcome.count(INSIDE) or (args.strict and outcome.count(ON_LINE)):
        return 1
    if outcome.count(UNSETTLED) or outcome.count(OFF) == len(outcome.results):
        return 3
    return 0


def _offset(text: str):
    place, equals, pair = text.partition("=")
    values = pair.split(",")
    if not place or not equals or len(values) != 2:
        raise SettingsError(f"--voltage-offset should look like inverter=0.01,0.04, not {text!r}")
    return place, (number(values[0], "--voltage-offset"), number(values[1], "--voltage-offset"))


def zone_text(plant_type: str) -> str:
    lines = []
    for curve in (rule.PLANT_TYPES[plant_type], rule.FREQUENCY):
        lines.append(f"{curve.name}, {curve.clause}")
        for band in reversed(curve.bands):
            if band.seconds == 0:
                need = "may trip"
            elif band.continuous:
                need = "stay on, no time limit"
            else:
                need = f"stay on for {seconds(band.seconds)}"
            if band.high == rule.CONTINUOUS:
                span = f"above {plain(band.low)}"
            elif band.low == 0:
                span = f"below {plain(band.high)}"
            else:
                span = f"{plain(band.low)} to {plain(band.high)}"
            lines.append(f"  {span + ' ' + curve.unit:<20} {need}")
        lines.append("")
    lines.append(f"Source: {rule.STANDARD_URL}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
