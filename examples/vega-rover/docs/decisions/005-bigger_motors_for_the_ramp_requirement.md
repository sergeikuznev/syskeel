# 005. Bigger motors for the ramp requirement

- **Date:** 2026-11-26
- **Status:** Proposed
- **Related:** MOB-001, FM-004

## Context
MOB-001 failed: the robot stalls at 12° (needs 15°).

## Options
1. **JGA25-370 at 170 rpm (higher gear ratio):** more torque, top speed drops to 0.35 m/s, which breaks SYS-004.
2. **JGB37-520 at 330 rpm:** torque and speed both fine, +120 g and needs a bigger driver than the TB6612.

## Decision
Not decided yet; leaning to option 2 with a DRV8874 driver.

## Consequences
Would change MOB parts, the driver footprint and the power budget. Waiting on a ramp test with borrowed motors.
