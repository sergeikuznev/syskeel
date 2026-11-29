# VEGA pre-power checklist

Run this before powering up after any hardware change.
Every line exists because something broke, or nearly did. Add lines on the page: + New › Checklist line.

## Wiring
- [ ] No loose or exposed conductors near the chassis or moving parts.
- [ ] XT60 on the battery fully seated, no bent pins.

## Electrical checks (multimeter, power disconnected)
- [ ] No short between supply + and GND.
- [ ] 5 V rail to GND reads more than 1 kΩ.
- [ ] Motor driver VM and logic GND are not swapped.

## First power-up
- [ ] Power through a current-limited bench supply first if possible.
- [ ] Emergency stop cuts motor power.
- [ ] Wheels off the ground for the first motor command.

## History
| Date | Line added | Why |
|---|---|---|
| 2026-10-28 | 5 V rail to GND reads more than 1 kΩ | A solder bridge on the buck output killed a Pi |
| 2026-11-04 | Motor driver VM and logic GND are not swapped | Reversed JST lead, driver smoked |
| 2026-11-09 | Wheels off the ground for the first motor command | Robot drove off the bench |
| 2026-11-15 | XT60 on the battery fully seated | Intermittent brown-outs on bumps |
