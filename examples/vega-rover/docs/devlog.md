# VEGA devlog

Newest entry at the top. Ten minutes a week: what was done, what broke,
what is next.

---

## 2026-11-26
- Ramp test failed at 12° (MOB-001). Motors hit their current limit before the driver does. Wrote decision 005.
- Borrowed two JGB37-520 motors from the lab for a comparison next week.

## 2026-11-23
- LoRa range test along the car park: 99.2% packets at 150 m (COMM-001 verified).
- Antenna orientation matters a lot: vertical is 8 dB better than flat.

## 2026-11-19
- E-stop scope test: 8 ms from button press to 0 V at the motor driver.
- Moved the e-stop to the top plate so it is reachable from all sides (SAF-002).

## 2026-11-18
- Full runtime test: 104 min until the 6.6 V cut-off. Low-battery stop worked first time.

## 2026-11-14
- Control loop jitter measured with a logic analyser: 0.31 ms worst case.
- micro-ROS link-loss stop added to the firmware watchdog.
