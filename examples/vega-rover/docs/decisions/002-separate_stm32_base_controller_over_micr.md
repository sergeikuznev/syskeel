# 002. Separate STM32 base controller over micro-ROS

- **Date:** 2026-10-05
- **Status:** Accepted
- **Related:** OBC-001, OBC-002

## Context
The wheel loop needs hard 100 Hz timing and must stop the motors if the computer crashes.

## Options
1. **Drive motors straight from the Pi:** fewer parts, but Linux timing is not guaranteed and a crash leaves the motors running.
2. **STM32F411 running micro-ROS over USB:** deterministic loop, its own watchdog, topics appear in ROS 2 like any node.

## Decision
STM32F411 Black Pill running FreeRTOS and micro-ROS, connected to the Pi over USB.

## Consequences
The micro-ROS agent must run on the Pi. The link-loss stop (OBC-002) lives in firmware, not in ROS.
