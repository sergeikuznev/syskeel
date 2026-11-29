# 004. Hardware e-stop in the battery line

- **Date:** 2026-10-20
- **Status:** Accepted
- **Related:** SAF-001, FDIR-001

## Context
Emergency stop must not depend on any software.

## Options
1. **Software stop button on a GPIO:** simple, but useless if the firmware hangs.
2. **Latching NC switch in series with the battery:** cuts everything, including the computer.
3. **Switch in the motor power line only:** motors stop, computer keeps logging.

## Decision
Latching NC switch between the battery and the power monitor (option 2), rated 10 A.

## Consequences
The computer also loses power on e-stop, so the log of the event comes from the base controller. Revisit option 3 if we need logs after a stop.
