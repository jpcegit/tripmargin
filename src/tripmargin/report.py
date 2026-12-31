"""Turn a result into text, JSON or a web page."""

from __future__ import annotations

import json
import math
import textwrap
from decimal import Decimal
from html import escape

from . import rule
from .check import CLEAR, INSIDE, LABELS, OFF, ON_LINE, UNSETTLED, PlantResult, Result, curve_for
from .model import HIGH_SIDE, plain

SYMBOLS = {INSIDE: "✕", ON_LINE: "!", UNSETTLED: "?", CLEAR: "✓", OFF: "–"}
LIMITS = (
    "This checks settings on paper against the numbers in PRC-029-2. It doesn't show that a plant "
    "would ride through a real event, and it isn't a compliance finding. It doesn't look at control "
    "behavior, auxiliary power, DC side, overcurrent or loss-of-synchronism trips, or documented "
    "hardware limits (Requirement R4)."
)


def headline(outcome: PlantResult) -> str:
    total = len(outcome.results) - outcome.count(OFF)
    word = "setting" if total == 1 else "settings"
    if total == 0:
        return "Every stage is switched off, so there was nothing to check."
    parts = []
    for status, singular, plural in (
        (INSIDE, "reaches into the zone the plant must ride through", "reach into the zone the plant must ride through"),
        (ON_LINE, "is on its edge", "are on its edge"),
        (UNSETTLED, "needs more information", "need more information"),
        (CLEAR, "is clear", "are clear"),
    ):
        n = outcome.count(status)
        if n:
            parts.append(f"{n} {singular if n == 1 else plural}")
    return f"Of {total} {word} checked, " + _join(parts) + "."


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


# --- text -----------------------------------------------------------------------


def as_text(outcome: PlantResult, width: int = 88) -> str:
    plant = outcome.plant
    out = [f"{plant.name}: {headline(outcome)}", "Voltage is checked against " + rule.PLANT_TYPES[plant.type].name + ".", ""]
    out[0] = textwrap.fill(out[0], width)
    for warning in plant.warnings:
        out += [textwrap.fill("Note: " + warning, width), ""]
    for i, result in enumerate(outcome.results, 1):
        stage = result.stage
        place = "" if stage.location == HIGH_SIDE else f", at {stage.location}"
        verb = "blocks current" if stage.action == "block" else "trips"
        out.append(f"{i}. [{LABELS[result.status]}] {stage.name}")
        out.append(f"   {stage.quantity.replace('_', ' ')}: {verb} {stage.setting}{place}")

        def add(prefix: str, text: str) -> None:
            out.append(textwrap.fill(text, width, initial_indent=f"   {prefix}", subsequent_indent="   " + " " * len(prefix)))

        for reason in result.reasons:
            add("Why: ", f"{reason.text} ({reason.clause})")
        if result.example:
            add("Example: ", result.example)
        if result.fixes:
            add("To clear it: ", " ".join(result.fixes))
        for note in result.notes:
            add("Note: ", note)
        if result.status == CLEAR:
            add("Room: ", _room(result))
        out.append("")
    out.append(textwrap.fill(LIMITS, width))
    return "\n".join(out) + "\n"


def _room(result: Result) -> str:
    parts = []
    if result.pickup_margin is not None:
        parts.append(f"the pickup could move {plain(result.pickup_margin)} {result.stage.unit} before it reached the zone")
    if result.required and result.delay_margin is not None:
        parts.append(f"the delay is {plain(result.delay_margin)} s longer than needed")
    text = " and ".join(parts) or "clear at any setting"
    return text[0].upper() + text[1:] + "."


# --- JSON -----------------------------------------------------------------------


def as_dict(outcome: PlantResult) -> dict:
    def value(x: Decimal | None):
        if x is None:
            return None
        return "no limit" if abs(x) == Decimal("Infinity") else float(x)

    return {
        "plant": outcome.plant.name,
        "type": outcome.plant.type,
        "standard": "PRC-029-2",
        "standard_url": rule.STANDARD_URL,
        "status": outcome.status,
        "summary": headline(outcome),
        "warnings": list(outcome.plant.warnings),
        "stages": [
            {
                "name": r.stage.name,
                "quantity": r.stage.quantity,
                "side": r.stage.side,
                "action": r.stage.action,
                "pickup": value(r.stage.pickup),
                "comparison_pickup": value(r.comparison_pickup),
                "delay_s": value(r.stage.delay),
                "window_s": value(r.stage.window),
                "location": r.stage.location,
                "status": r.status,
                "required_s": value(r.required),
                "delay_margin_s": value(r.delay_margin),
                "pickup_margin": value(r.pickup_margin),
                "reasons": [{"clause": x.clause, "text": x.text} for x in r.reasons],
                "example": r.example or None,
                "fixes": r.fixes,
                "notes": r.notes,
            }
            for r in outcome.results
        ],
        "limits": LIMITS,
    }


def as_json(outcome: PlantResult) -> str:
    return json.dumps(as_dict(outcome), indent=2, ensure_ascii=False) + "\n"


# --- web page --------------------------------------------------------------------

_CSS = """
:root{color-scheme:light dark;--page:#fafafa;--card:#fff;--ink:#191919;--soft:#666;--line:#e7e7e7;--zone:#d9dde3;--zone-ink:#4a4f57}
@media(prefers-color-scheme:dark){:root{--page:#111;--card:#191919;--ink:#efefef;--soft:#9c9c9c;--line:#303030;--zone:#34393f;--zone-ink:#c3c8cf}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:60rem;margin:0 auto;padding:2rem 1rem}h1{font-size:1.5rem;margin:0 0 .25rem}h2{font-size:1.1rem;margin:2rem 0 .5rem}
.lead{font-size:1.1rem;margin:.25rem 0 0}.soft{color:var(--soft)}figure{margin:1rem 0;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:1rem;overflow-x:auto}
figcaption{font-weight:600;margin-bottom:.25rem}svg{display:block;width:100%;min-width:34rem;height:auto}svg text{font:12px system-ui,sans-serif;fill:var(--soft)}
svg .num{font-weight:700;fill:#fff}svg .num.dark{fill:#0b0b0b}svg .zone{fill:var(--zone)}svg .in{fill:var(--zone-ink)}svg .grid{stroke:var(--line)}
article{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:1rem;margin:.75rem 0}article h3{margin:0;font-size:1rem}
.badge{display:inline-block;border-radius:4px;padding:0 .5rem;font-size:.8rem;font-weight:700;margin-right:.5rem;color:#fff}
.inside{background:#dc3c3d;fill:#dc3c3d}.on_line{background:#fbb315;fill:#fbb315}.badge.on_line,.badge.unsettled,.badge.clear{color:#0b0b0b}
.unsettled{background:#f18a59;fill:#f18a59}.clear{background:#0aac23;fill:#0aac23}.off{background:#666;fill:#666}
.mark{stroke:var(--card);stroke-width:2}dl{margin:.5rem 0 0;display:grid;grid-template-columns:7rem 1fr;gap:.25rem .75rem}dt{color:var(--soft)}dd{margin:0}
@media(max-width:36rem){dl{grid-template-columns:1fr}dt{margin-top:.25rem}}
"""


def as_html(outcome: PlantResult) -> str:
    plant = outcome.plant
    e = lambda text: escape(str(text), quote=True)  # noqa: E731
    charts = _charts(outcome)
    cards = []
    for i, r in enumerate(outcome.results, 1):
        rows = [("Setting", f"{'Blocks current' if r.stage.action == 'block' else 'Trips'} {r.stage.setting}")]
        if r.stage.location != HIGH_SIDE:
            rows.append(("Set at", r.stage.location))
        rows += [("Why", f"{x.text} ({x.clause})") for x in r.reasons]
        if r.example:
            rows.append(("Example", r.example))
        if r.fixes:
            rows.append(("To clear it", " ".join(r.fixes)))
        if r.status == CLEAR:
            rows.append(("Room", _room(r)))
        rows += [("Note", x) for x in r.notes]
        cards.append(
            f'<article><h3><span class="badge {r.status}">{SYMBOLS[r.status]} {LABELS[r.status].capitalize()}</span>'
            f"{i}. {e(r.stage.name)}</h3><dl>"
            + "".join(f"<dt>{e(k)}</dt><dd>{e(v)}</dd>" for k, v in rows)
            + "</dl></article>"
        )
    warnings = "".join(f"<p>{e(w)}</p>" for w in plant.warnings)
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{e(plant.name)}: ride-through settings</title><style>{_CSS}</style></head><body><main>"
        f"<h1>{e(plant.name)}</h1><p class=\"lead\">{e(headline(outcome))}</p>"
        f'<p class="soft">Voltage is checked against {e(rule.PLANT_TYPES[plant.type].name)} of '
        f'<a href="{e(rule.STANDARD_URL)}">NERC PRC-029-2</a>.</p>{warnings}{charts}'
        f"<h2>Each setting</h2>{''.join(cards)}"
        f'<h2>What this doesn\'t cover</h2><p class="soft">{e(LIMITS)}</p></main></body></html>\n'
    )


# The chart puts time across (each step ten times the last) and level up. The
# shaded area is where the plant must stay on, so a mark inside it is a problem.
_W, _H, _LEFT, _RIGHT, _TOP, _BOTTOM = 760, 340, 52, 16, 12, 44
_T0, _T1 = -3.0, 4.0  # 1 ms to 10,000 s


def _charts(outcome: PlantResult) -> str:
    groups = (
        ("voltage", "Voltage settings", "per unit", 0.0, 1.45, [0, .25, .5, .7, .9, 1.05, 1.2, 1.4]),
        ("frequency", "Frequency settings", "Hz", 56.0, 63.0, [56, 57, 58.8, 60, 61.2, 61.8, 63]),
    )
    return "".join(
        _chart(outcome, *g) for g in groups if any(r.stage.quantity == g[0] for r in outcome.results)
    )


def _chart(outcome, quantity, title, unit, low, high, ticks) -> str:
    def x(t: float) -> float:
        p = _T0 if t <= 0 else min(max(math.log10(t), _T0), _T1)
        return _LEFT + (p - _T0) / (_T1 - _T0) * (_W - _LEFT - _RIGHT)

    def y(v: float) -> float:
        v = min(max(v, low), high)
        return _TOP + (high - v) / (high - low) * (_H - _TOP - _BOTTOM)

    marks = [(i, r) for i, r in enumerate(outcome.results, 1) if r.stage.quantity == quantity]
    curve = curve_for(outcome.plant, marks[0][1].stage)
    if quantity == "voltage":
        curve = rule.PLANT_TYPES[outcome.plant.type]
    parts = []
    for band in curve.bands:
        if band.seconds == 0:
            continue
        end = 10 ** _T1 if band.continuous else float(band.seconds)
        top, bottom = y(min(float(band.high), high)), y(float(band.low))
        parts.append(f'<rect class="zone" x="{x(0):.1f}" y="{top:.1f}" width="{x(end) - x(0):.1f}" height="{bottom - top + .3:.1f}"/>')
    for tick in ticks:
        parts.append(f'<line class="grid" x1="{_LEFT}" x2="{_W - _RIGHT}" y1="{y(tick):.1f}" y2="{y(tick):.1f}"/>'
                     f'<text x="{_LEFT - 8}" y="{y(tick) + 4:.1f}" text-anchor="end">{tick:g}</text>')
    for power, label in ((-3, "1 ms or less"), (-2, "10 ms"), (-1, "0.1 s"), (0, "1 s"), (1, "10 s"), (2, "100 s"), (3, "1,000 s")):
        anchor = "start" if power == -3 else "middle"
        parts.append(f'<text x="{x(10.0 ** power):.1f}" y="{_H - _BOTTOM + 18}" text-anchor="{anchor}">{label}</text>')
    parts.append(f'<text x="{_LEFT}" y="{_H - 6}">Across: time before the setting acts. Up: {title.split()[0].lower()} in {unit}.</text>')
    parts.append(f'<text class="in" x="{x(20):.1f}" y="{y(sum((float(b.low) + float(b.high)) / 2 for b in curve.bands if b.continuous and b.low > 0) / sum(1 for b in curve.bands if b.continuous)) + 4:.1f}">Must stay on</text>')
    placed: list[tuple[float, float]] = []
    for i, r in marks:
        level = r.stage.pickup if r.comparison_pickup is None else r.comparison_pickup
        px, py = x(float(r.stage.delay)), y(float(level))
        px = max(px, _LEFT + 12)
        while any(abs(px - a) < 21 and abs(py - b) < 21 for a, b in placed):
            px += 21  # side by side when two settings share a spot
        placed.append((px, py))
        dark = " dark" if r.status in (ON_LINE, UNSETTLED, CLEAR) else ""
        moved = f" High-side comparison at {plain(level)} pu." if level != r.stage.pickup else ""
        tip = escape(f"{i}. {r.stage.name}: {r.stage.setting}.{moved} {LABELS[r.status].capitalize()}")
        parts.append(f'<g><title>{tip}</title><circle class="mark {r.status}" cx="{px:.1f}" cy="{py:.1f}" r="10"/>'
                     f'<text class="num{dark}" x="{px:.1f}" y="{py + 4:.1f}" text-anchor="middle">{i}</text></g>')
    seen = [s for s in LABELS if any(r.status == s for _, r in marks)]
    key = " · ".join(f"{SYMBOLS[s]} {LABELS[s].lower()}: {', '.join(str(i) for i, r in marks if r.status == s)}" for s in seen)
    if any(r.comparison_pickup is not None and r.comparison_pickup != r.stage.pickup for _, r in marks):
        key += ". Adjusted points show the high-side voltage used for comparison."
    return (
        f"<figure><figcaption>{title}</figcaption><p class=\"soft\" style=\"margin:0 0 .5rem\">"
        f"Numbers match the list below. {escape(key)}</p>"
        f'<svg viewBox="0 0 {_W} {_H}" role="img" aria-label="{title} against the zone the plant must ride through">{"".join(parts)}</svg></figure>'
    )
