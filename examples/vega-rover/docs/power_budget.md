# Power budget

Steady-state draw while driving the route, measured on 2026-11-18 unless marked (est.).

| Load | Rail | Current | Power |
|---|---|---|---|
| Raspberry Pi 5 + camera | 5 V | 1.1 A | 5.5 W |
| RPLIDAR C1 | 5 V | 0.25 A | 1.3 W |
| Base controller + IMU + LoRa | 5 V | 0.2 A | 1.0 W |
| Two drive motors (flat, 0.4 m/s) | 7.4 V | 0.85 A | 6.3 W |
| Buck converter loss (90%) | | | 0.9 W |
| **Total** | | | **15.0 W** |

Usable battery energy: 2S 5000 mAh × 7.4 V × 0.85 = **31.5 Wh** (EPS-001)
Predicted runtime: 31.5 / 15.0 = 126 min. Measured: 104 min (motors draw more on rough floor).
