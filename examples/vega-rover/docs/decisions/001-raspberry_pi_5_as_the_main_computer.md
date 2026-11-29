# 001. Raspberry Pi 5 as the main computer

- **Date:** 2026-10-02
- **Status:** Accepted
- **Related:** OBC-003, GNC-001

## Context
We need ROS 2 Jazzy, Nav2 and a camera on a 2.5 kg robot with a 30 Wh battery.

## Options
1. **Raspberry Pi 5 (8 GB):** runs Nav2 fine, 4–7 W, cheap, good camera support. No GPU for learning-based perception.
2. **Jetson Orin Nano:** GPU, but 7–15 W, more expensive and heavier with its carrier board.

## Decision
Raspberry Pi 5, 8 GB.

## Consequences
Power budget stays inside EPS-001. Gesture detection (planned) must run on the CPU; revisit if it is too slow.
