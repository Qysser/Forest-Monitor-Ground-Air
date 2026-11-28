# Forest Monitor — Ground–Air

> **Research prototype — incomplete and under active development.** The reported field trial demonstrates the PIR-triggered flight sequence; planned sensing, imaging, smoke classification, and obstacle avoidance are not implemented here.

This repository preserves the **Forest_Monitor_Field_Trial** version of the ground station. The project connects an ESP32/PIR ground alert to an ArduPilot quadcopter mission. The owner reported successful physical field flights with this version. The application code has been copied without changing its mission logic.

## Current implementation

- Read `SENSOR=S1;EVENT=MOTION` and `SENSOR=S1;EVENT=CLEAR` from the ESP32 over serial (`COM9`, 115200 baud).
- Connect to the aircraft through wireless MAVLink telemetry (`COM11`).
- Associate S1 with the fixed coordinates currently embedded in the code.
- After an enabled motion alert and required checks, upload and verify an onboard AUTO mission: take off, visit S1, fly a small square around it, and return to the recorded launch location by RTL.
- Log sensor events locally in `events.jsonl` (ignored by Git).

**Scope:** PIR detects motion, not fire. This version does not acquire images, classify smoke, use LoRa ground stations, or perform obstacle avoidance. Wireless charging, mobile sensor registration, and an airborne communications relay are future research topics, not implemented features.

## Run on Windows

```powershell
py -m pip install -r requirements.txt
py app.py
```

Close any other software holding `COM9` or `COM11`. Read [the original field-trial instructions](README_AR.txt) for the mission requirements and parameter checks. Those instructions were written before the reported successful field test; their introductory statement that flight had not yet been validated describes the state *when that document was created*.

## Tests

```powershell
py -m unittest test_field_mission.py
```

These tests use mocked MAVLink connections; they do not fly an aircraft. Do not confuse them with the owner's observed field test.

## Repository hygiene

S1 coordinates are hard-coded in `app.py`, `engine.py`, and `field_mission.py`, so the repository still contains location information. Do not make it public without reviewing those coordinates and all other deployment details. Runtime logs, flight recordings, credentials, and local configuration files are excluded by `.gitignore`.

## Next research steps

Register multiple sensor locations through a phone, add wildfire-relevant air measurements and still-image capture, measure alert-to-evidence latency and energy use, and compare ground-only with ground-plus-air confirmation. Keep prospective features distinct from measured results.
