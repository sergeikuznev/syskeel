# VEGA requirements

Each requirement: an ID, a measurable "shall", the reason, how it is verified,
and its status. Never reuse or renumber IDs; mark dropped ones as Deleted.

**Verification methods:** T = Test, I = Inspection, A = Analysis, D = Demonstration
**Status:** Draft, Approved, Verified, Failed, Deleted

One section per subsystem, in the order set on the page under Setup.
The page (+ New › Requirement) adds each requirement to its section and creates the section if needed.

## SYS: Whole robot

| ID | Requirement | Rationale | Method | Status | Evidence |
|---|---|---|---|---|---|
| SYS-001 | The robot shall operate for at least 90 min on one charge while driving the inspection route | One full tunnel survey plus return, with margin | T | Verified | 2026-11-18: 104 min to cut-off on the test loop, runtime_2026-11-18.csv, runtime_2026-11-18.png |
| SYS-002 | The robot shall weigh no more than 2.5 kg including the battery | One person carries it down a ladder | I | Verified | 2026-11-10: 2.18 kg on the kitchen scale with battery |
| SYS-003 | The robot shall fit through a 300 mm × 250 mm opening | Smallest access hatch on the site | I | Approved |  |
| SYS-004 | The robot shall drive at up to 0.5 m/s on flat concrete | Survey speed set by the camera's motion blur limit | T | Draft |  |

## OBC: On-board computing

| ID | Requirement | Rationale | Method | Status | Evidence |
|---|---|---|---|---|---|
| OBC-001 | The base controller shall run the wheel control loop at 100 Hz with less than 1 ms jitter | Odometry and PID quality depend on a steady loop | T | Verified | 2026-11-14: 0.31 ms max jitter over 10 min, loop_jitter.csv |
| OBC-002 | The base controller shall stop both motors within 200 ms of losing the micro-ROS link | A crashed computer must not leave the robot driving | T | Verified | 2026-11-21: 140 ms worst of 20 cable pulls, link_loss.csv |
| OBC-003 | The main computer shall boot and start all nodes within 60 s of power-on | Field restarts must be quick | D | Approved |  |

## MOB: Mobility

| ID | Requirement | Rationale | Method | Status | Evidence |
|---|---|---|---|---|---|
| MOB-001 | The drive shall climb a 15° concrete ramp at 0.2 m/s | Steepest ramp in the tunnel survey area | T | Failed | 2026-11-25: stalled at 12°, motors current-limited, ramp_test.png (see FM-004) |
| MOB-002 | Wheel odometry shall drift less than 3% of distance over a 10 m straight | Dead-reckoning between lidar fixes | T | Verified | 2026-11-16: 1.7% over 10 m, 5 runs, odom_drift.csv |

## GNC: Guidance, navigation and control

| ID | Requirement | Rationale | Method | Status | Evidence |
|---|---|---|---|---|---|
| GNC-001 | The fused pose shall drift less than 0.5 m over a 50 m loop without lidar | Survives short lidar dropouts | T | Approved |  |
| GNC-002 | The robot shall detect obstacles taller than 50 mm at 0.25 m in front | Stop before hitting pipes and debris | T | Verified | 2026-11-20: 30/30 stops, closest 0.27 m, tof_stops.csv |
| GNC-003 | The IMU shall be sampled at 1 kHz with a gyro noise below 0.01 °/s/√Hz | Heading estimate quality | A | Draft |  |

## COMM: Communications

| ID | Requirement | Rationale | Method | Status | Evidence |
|---|---|---|---|---|---|
| COMM-001 | The telemetry link shall deliver a status packet every 1 s at 150 m line of sight | Ground station sees the robot at the far end of the tunnel | T | Verified | 2026-11-23: 99.2% packets at 150 m, lora_range.csv, lora_range.png |
| COMM-002 | The ground station shall be able to send a stop command that the robot acts on within 2 s | Remote stop over the radio | T | Approved |  |

## EPS: Electrical power

| ID | Requirement | Rationale | Method | Status | Evidence |
|---|---|---|---|---|---|
| EPS-001 | The battery shall supply at least 30 Wh usable energy | Covers SYS-001 with 20% margin | A | Verified | 2026-11-08: 2S 5000 mAh × 7.4 V × 0.85 = 31.5 Wh, power_budget.md |
| EPS-002 | The robot shall report pack voltage and current at 2 Hz with ±1% accuracy | Runtime prediction and low-battery stop | T | Verified | 2026-11-12: ±0.4% against a bench meter, ina226_cal.csv |
| EPS-003 | The robot shall stop driving when the pack falls below 6.6 V under load | Protects the LiPo from over-discharge | T | Verified | 2026-11-18: stop at 6.62 V, runtime_2026-11-18.csv |

## SAF: Safety

| ID | Requirement | Rationale | Method | Status | Evidence |
|---|---|---|---|---|---|
| SAF-001 | Pressing the emergency stop shall cut motor power in hardware within 50 ms | Must work even if all software has crashed | T | Verified | 2026-11-19: 8 ms from button to 0 V at the driver, estop_scope.png |
| SAF-002 | The emergency stop shall be reachable from the top and both sides of the robot | Anyone near the robot can hit it | I | Approved |  |

## FDIR: Fault handling

| ID | Requirement | Rationale | Method | Status | Evidence |
|---|---|---|---|---|---|
| FDIR-001 | Every severity 3 or 4 fault in fdir.md shall have an automatic response | Nothing mission-ending relies on a human noticing | I | Approved |  |
| FDIR-002 | The robot shall log every fault response with a timestamp to the SD card | Post-run diagnosis | D | Draft |  |
