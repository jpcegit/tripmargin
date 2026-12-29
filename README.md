# tripmargin

Checks a solar, battery or wind plant's protection settings against the zone in
which NERC's PRC-029-2 says the plant must stay connected.

When a line faults somewhere on the grid, voltage and frequency jump for a
moment. Big solar, battery and wind plants are supposed to ride through that.
Some have protection set so tightly that they switch off instead, and the grid
loses hundreds of megawatts at once. NERC's reports on events in
[California](https://www.nerc.com/globalassets/our-work/reports/event-reports/nerc_2021_california_solar_pv_disturbances_report.pdf),
[Texas](https://nerc.com/globalassets/our-work/reports/white-papers/nerc_2022_odessa_disturbance_report-1.pdf) and
[Utah](https://www.nerc.com/globalassets/our-work/reports/event-reports/nerc_2023_southwest_ut_disturbance_report.pdf)
describe it happening again and again. In a
[2023 review](https://www.nerc.com/globalassets/our-work/white-papers/nerc_inverter-based_resource_performance_issues_public_report_2023.pdf)
NERC counted about 5,200 MW of plants whose voltage and frequency trip settings
reached into the no-trip zone of the older rule, PRC-024.

Give tripmargin the settings and it says which ones reach into the zone of the
new rule, by how much, and gives a disturbance that would show it:

```console
$ tripmargin check examples/solar_plant.json
Example solar plant: Of 8 settings checked, 4 reach into the zone the plant must ride
through, 1 is on its edge and 3 are clear.
Voltage is checked against Table 2 (solar, battery and all others).

1. [INSIDE THE ZONE] Plant relay 27-1
   voltage: trips under 0.88 pu for 3 s
   Why: At just below 0.88 pu the plant must stay on for 6 s. This stage would trip
        after 3 s. (Attachment 1, Table 2)
   Example: Voltage held at 0.79 pu for 6 s: the rule says stay on, and this stage would
            trip after 3 s.
   To clear it: Raise the delay above 6 s. Or keep the delay and move the pickup to 0.7
                pu or lower.
```

`--report html -o report.html` writes the same thing as a page with a chart.

## What it can't tell you

- **A clear result is not compliance.** It means the numbers you typed in don't
  reach into the zone. It doesn't show that the plant would ride through a real
  event, and only an engineer who knows the plant can judge that.
- It looks at settings on paper. If you have a recording of a real or simulated
  event, use [ridethrough](https://github.com/tech4biz-yasha/ridethrough), which
  grades recordings against the same rule. The two fit together.
- It doesn't cover control behavior, auxiliary power, the DC side, overcurrent or
  loss-of-synchronism trips. Several real events were caused by those.
- It doesn't know about documented hardware limits, which Requirement R4 allows
  for some older plants.
- It hasn't been used on a real plant yet, and no protection engineer has
  reviewed it. If you are one, please open an issue.

## Install

Python 3.10 or newer. It has no other dependencies.

```console
git clone https://github.com/jpcegit/tripmargin
cd tripmargin
python -m pip install .
tripmargin check examples/solar_plant.json
```

## Settings files

| Kind | What to pass |
|---|---|
| JSON | see [examples/solar_plant.json](examples/solar_plant.json) |
| CSV | columns `name,quantity,side,pickup,delay_s`, and the optional ones below |
| PSS/E `.dyr` | the `VTGTPAT` and `FRQTPAT` relay models are read, the rest is skipped |
| EPRI common file format `.csv` | the trip settings of an IEEE 1547 inverter |

CSV, `.dyr` and EPRI files don't say what kind of plant it is, so add
`--type wind` or `--type other`. Table 1 of the rule is for wind plants with type 3
or 4 turbines, alone or in a hybrid plant, connected by AC lines. Table 2 is for
solar, batteries, and wind on its own DC link.

`quantity` is one of `voltage`, `frequency` (Hz), `volts_per_hertz`, `rocof`
(Hz/s), `phase_jump` (degrees) or `deviation_count`. Voltages are in per unit, so
1.0 is normal. The optional fields matter more than they look:

| Field | Why it matters |
|---|---|
| `window_s` | How long the voltage or frequency is averaged. The rule bars instant trips on an unfiltered voltage and settings based on single-point measurements. Left out, a very fast trip comes back as *not settled* rather than clear. |
| `location` | Where the relay measures. The rule is written for the high side of the main transformer. A setting anywhere else can only be settled once you give the voltage difference in `voltage_offsets`. |
| `action` | `trip`, or `block` for an inverter that stops feeding current but stays connected (momentary cessation). |
| `pickup_tolerance`, `delay_tolerance_s` | Measuring error to allow for. |

## What the answers mean

| Answer | Meaning |
|---|---|
| Inside the zone | There is a disturbance the rule says to ride through and this setting would not. The report gives one. |
| On the line | Not inside as written, but so close that ordinary measuring error could put it there. |
| Not settled | The answer depends on something the settings don't say. The report says what. |
| Clear | No level and duration in the rule's tables would trip it. |

The command ends with exit code 0 when everything is clear or on the line, 1 when
something is inside, 3 when nothing is inside but something isn't settled, and 2 when
the file can't be read. With `--strict`, on the line also gives 1.

[docs/how-it-decides.md](docs/how-it-decides.md) goes through each check.

## How it was tested

**Against the rule.** The tables were typed in twice, separately. The tests draw
random settings, search for a disturbance that breaks them using the second copy,
and compare. Every example disturbance the tool prints is checked the same way.

**Against settings that failed.** NERC's public reports print some of the settings
that switched plants off. The rule is newer than these events, so this asks
whether the check would have pointed at the right settings.

| | Settings that acted in a real event | Inside | Not settled | Called clear |
|---|---:|---:|---:|---:|
| [Read before the code was written](benchmarks/published_settings.json) | 13 | 12 | 1 | 0 |
| [Read after the code was finished](benchmarks/held_out_settings.json) | 9 | 7 | 2 | 0 |

Read these with care. There are few of them, all seven flagged in the second row
are momentary cessation, which the new rule plainly doesn't allow at those
voltages, and a tool that flagged everything would score well too. The three not
settled have levels right at the edge of what the rule allows, but act so fast that the way voltage or
frequency is measured decides the matter, and the reports don't give it for those
settings. One is the 57 Hz, 10 ms trip behind the 2016 Blue Cut fire event, where
inverters misread a distorted voltage wave as low frequency.

Of the settings that plants put in *after* those events, tripmargin finds two
still inside the new zone. One is 0.9 pu for 5 s, where the rule now asks solar
plants for 6 s. The other is 57.5 Hz for 2 s, where it asks for 299 s. That says
nothing about those plants today: the changes were made before this rule existed.

The numbers were copied from the reports with the page noted beside each. Check them
against the reports before you rely on them. To run it yourself:
`python benchmarks/run.py`, then the same with `benchmarks/held_out_settings.json`.

**Against files from other people.** The `.dyr` reader was tried on 25 model files
from two public research projects. It read the relays in 20, and said that the
other 5 have none.

## The rule

The tables come from [PRC-029-2](https://www.nerc.com/globalassets/standards/reliability-standards/prc/prc-029-2.pdf).
It is written for inverter plants on the bulk grid, and for ones of 20 MVA or more
connected at 60 kV or higher. According to
[GridStrong's page on it](https://www.gridstrong.ai/help-center/prc-029-2), it took
effect on October 1, 2026, with the plants newly covered following on January 1,
2027. NERC's
[draft implementation plan](https://www.nerc.com/globalassets/standards/projects/2025-05/formal-posting-2/project-2025-05-implementation-plan-redline_.pdf)
gives the same January date. The final plan hasn't been checked here, so confirm
dates with your regional entity.

This is an independent project. NERC, EPRI, Siemens and the authors of ridethrough
have no part in it.

## License

[MIT](LICENSE)
