# VEGA fault table (FDIR / FMEA)

One row per thing that can go wrong. FDIR = Fault Detection, Isolation and Recovery.

- **Response:** make it safe now (stop, isolate). **Recovery:** get back to normal.
- **Severity:** 1 = annoying, 2 = mission degraded, 3 = mission lost, 4 = hardware damage.
  If one failure can lead to several outcomes, rate the worst credible one.
- **Req:** the requirement that promises this failure is handled.

| ID | Failure | Effect | Detection | Isolation / response | Recovery | Sev | Req |
|---|---|---|---|---|---|---|---|
| FM-001 | Battery voltage sags below 6.6 V | Motors brown out, LiPo damaged if it continues | battery_monitor reads INA226 at 2 Hz | safety_monitor raises /estop, motors stop | Drive back on reserve power or carry out; recharge | 4 | EPS-003 |
| FM-002 | micro-ROS link to the computer lost | No velocity commands, robot could keep driving | Base controller: no agent ping for 100 ms | Base controller sets PWM to 0 on its own | Reconnects automatically when the agent returns | 3 | OBC-002 |
| FM-003 | Lidar stops publishing /scan | No obstacle map, path follower blind | safety_monitor: /scan older than 0.5 s | Stop, keep ToF-only obstacle check | Restart the lidar driver; continue if it returns within 10 s | 2 | GNC-002 |
| FM-004 | Motor stall on a ramp | Drive current at limit, driver overheats | Wheel speed 0 while PWM above 60% for 1 s | Cut PWM, back down 0.3 m | Retry once at a lower speed, else report and wait | 2 | MOB-001 |
| FM-005 | LoRa link lost | Ground station loses telemetry | No packet acknowledged for 10 s | Robot continues the route, logs locally | Drive back towards the last good position until the link returns | 1 | COMM-001 |
| FM-006 | IMU returns frozen data | Heading drifts, EKF trusts bad data | Same sample 50 times in a row, or WHO_AM_I fails | EKF switches to wheel odometry only | Re-initialise the IMU over SPI2 | 2 | GNC-001 |
| FM-007 | Emergency stop pressed | Motor power cut | Hardware: power line opens; software sees driver voltage at 0 | Base controller latches PWM to 0 | Release the button and send a resume command | 1 | SAF-001 |
