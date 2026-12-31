# How it decides

All section names refer to
[PRC-029-2](https://www.nerc.com/globalassets/standards/reliability-standards/prc/prc-029-2.pdf).
The numbers live in one file, [`rule.py`](../src/tripmargin/rule.py).
`tripmargin zone --type other` prints them.

## The main check

A protection stage has a **pickup** (the level where it starts counting) and a
**delay** (how long it counts before it acts). The rule's tables give bands of
voltage or frequency, and how long the plant must stay on in each.

An undervoltage stage counts at every level below its pickup. So the check looks
at every band the pickup reaches, takes the longest time the rule asks for in any
of them, and compares it with the delay. If the delay is shorter, there is a
disturbance the rule says to ride through and the stage would not: a level in that
band, held for the full time. The report prints it. Overvoltage and frequency
stages work the same way.

Two margins come out of it:

- **delay margin**: the delay, less the longest time required
- **pickup margin**: how far the pickup could move before it reached a band that
  outlasts the delay

If either is zero, or within the measuring error you give, the answer is *on the
line* and not *clear*.

Numbers are kept exact (`Decimal`), because a pickup of 1.10 and an edge of 1.10
must compare as equal.

### Edges

The tables say `>` or `≥` for each row and the two tables differ at 1.10. A
pickup exactly at the limit for its delay is called *on the line* either way, so the
difference never decides an answer.

### Several dips in a row

Attachment 1 counts time separately in each band. A dip that passes through every
band could keep a slow undervoltage stage counting for longer than any single
band asks. The check doesn't call a setting inside for this alone. It adds a note
with the delay that would cover every such case.

## Fast trips and how voltage is measured

Item 10 of Attachment 1 doesn't allow instantaneous trips based on a voltage
filtered for less than one cycle (16.6 ms). A stage that acts in under a cycle is

- *inside* if its window is shorter than that, whatever its pickup,
- *not settled* if the file doesn't give a window, unless it is inside anyway.

This applies to trips, not to blocking.

Item 3 of Attachment 2 doesn't allow frequency settings based on an instantaneous
or single-point measurement. A window of 0 is *inside*. If the window isn't given
and the stage acts in under 50 ms, it is *not settled*; the rule gives 3 to 6 cycles, 50 to 100 ms, as typical.

## Where the setting is

The voltage tables apply at the high side of the main transformer. An inverter's
terminals usually sit a little higher or lower. If you give the lowest and highest
difference (`"voltage_offsets": {"inverter": [-0.02, 0.04]}`, terminal minus high
side), the check moves the pickup to the high side using both ends and keeps the
stricter answer. If it is inside at one end and not at the other, it is *not settled*.

The JSON field `pickup` keeps the original setting. For a curve, `comparison_pickup`
is the value used on that curve and in the chart. Where an offset is available,
the report gives the calculated boundary at the measuring point by adding the
same offset back to the high-side limit. The boundary is not an approved setting.

Without the difference, the two voltages are taken as equal. A stage that is inside
on that basis is reported as inside, with the difference it would take to change
that. Every other stage is *not settled*, with the difference that would tip it.

That is a simplification. The real difference changes with power, reactive power
and during a fault. A power-flow or transient study gives better numbers.

## Blocking

An inverter that stops feeding current without disconnecting (`"action": "block"`)
is held to Requirement R2: it may do that only in the permissive region, below
0.1 pu or above the high end of the zone. The check covers where blocking starts,
not whether current comes back within five cycles.

## Volts per hertz

The rule excuses a trip above 1.1 pu volts per hertz for more than 45 s, and above
1.18 for more than 2 s. A volts-per-hertz relay also acts where voltage is high or
frequency is low, and there the ordinary tables may already allow a trip. The
bands used are the longest the plant must stay on over every mix of voltage and
frequency that gives each ratio. The tests rebuild them by trying every mix.

## The rest

| Quantity | Inside when | Otherwise |
|---|---|---|
| `rocof` | pickup below 5 Hz/s (R3) | never *clear*: the limit doesn't count during faults, and settings can't show whether the stage is blocked then |
| `phase_jump` | pickup below 25° | never *clear*: above 25° a trip is excused only if no fault caused the jump |
| `deviation_count` | fewer than five deviations, or counted over more than 10 s | *clear*, or *not settled* if the counting time isn't given |

## Formats

Use distinct JSON keys and CSV columns. End each dynamics record with a slash.
For EPRI inputs, give one pickup and time per stage with matching suffixes.
If a file has multiple settings sets, export each set separately.

- **`.dyr`**: `VTGTPAT` and `FRQTPAT` have a low pickup, a high pickup, a relay time
  and a breaker time. Only the relay time is used as the delay. The breaker time is
  left out because a relay that has operated trips the plant even if the
  disturbance ends first. Name the high-side bus with `--high-side-bus`; other
  buses count as elsewhere. Default values from a planning model often aren't the
  settings in the field.
- **EPRI common file format**: labels such as `OV2_TRIP_V`. These are for inverters
  on distribution lines, which PRC-029-2 mostly doesn't cover.
- **SunSpec** trip models (707 to 710) aren't read. The public
  definitions don't settle how the points of the curve are meant to be joined.
