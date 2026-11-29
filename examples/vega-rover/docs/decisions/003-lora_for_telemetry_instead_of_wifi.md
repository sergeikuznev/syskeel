# 003. LoRa for telemetry instead of WiFi

- **Date:** 2026-10-11
- **Status:** Accepted
- **Related:** COMM-001, COMM-002

## Context
Tunnels block WiFi past a few tens of metres; we need status at 150 m.

## Options
1. **WiFi mesh with repeaters:** high bandwidth, but repeaters have to be placed and powered.
2. **LoRa 920 MHz:** low bandwidth (a status packet per second), but 150 m+ through bends.

## Decision
RFM95W LoRa module on SPI1 of the base controller. WiFi stays for development only.

## Consequences
No live video at range; the camera records to the SD card instead.
