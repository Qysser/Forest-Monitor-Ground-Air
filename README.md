<img src="assets/forest_guard_color.svg" alt="Forest Guard official shield and palm logo" width="88" align="right">

# Forest Monitor — Ground–Air

> **Academic research prototype — under active development.** The field-trial version focuses on ground sensing and UAV integration.

This repository preserves the **Forest_Monitor_Field_Trial** version of the ground station. The project connects an ESP32/PIR ground alert to an ArduPilot quadcopter mission. The repository preserves the field-trial implementation and its original mission logic.

## Latest field evidence — 16 December 2026

The operator reports **two completed outdoor autonomous inspection and return sorties** at a stadium, provisionally recorded as **field trial 03**. A separate ESP32-CAM PSRAM fallback produced images that were recovered after the trial, with manual photo sync. The [full illustrated field-trial report](https://github.com/Qysser/Forest-Monitor-Ground-Air/blob/evidence/field-trial-03-2026-12-16/evidence/field-trial-03-2026-12-16/README.md) includes the system map, sequence, 10 initial chat previews, 12 numbered camera previews, issues, evidence limitations and next measurements. The [archived trial summary #5](https://github.com/Qysser/Forest-Monitor-Ground-Air/issues/5) describes the observations and their limits. Engineering repairs, validation work and future ideas are kept separately in the [project backlog](PROJECT_BACKLOG.md). Supplied previews are not original JPEGs; image capture times/locations and flight-log correlation remain unverified. **The code on `main` is the earlier preserved flight-trial version**, not the integrated desktop/camera release.

## Project vision — persistent autonomous monitoring

Forest Guard aims to become an integrated, continuously operating environmental monitoring system. Its core purpose is to collect observations autonomously, analyse ground-sensor and aerial-image data, refresh environmental context and maintain an evolving location-linked database without routine manual input. Periodic survey data are intended to supplement continuous ground observations, including when no alarm is present.

Human involvement is an exceptional path for suspected or confirmed fire requiring response, maintenance or system faults, and uncertainty that remains unresolved after automatic reassessment. The design aims to maximise continuous autonomous operation and minimise exceptional intervention.

```mermaid
flowchart TD
    G[Continuous ground observations] --> A[Automatic environmental assessment]
    U[Periodic survey observations] -.-> A
    W[Weather and location context] -.-> A
    A --> DB[Automatic environmental database update]
    DB --> N[Next monitoring cycle]
    N --> G
    A -.-> X{Exceptional condition?}
    X -->|Fire response| H[Human intervention if required]
    X -->|Maintenance or unresolved uncertainty| H
    X -->|Normal| N
```

The diagram represents the target architecture for continuous data acquisition, multimodal assessment and automatic environmental database updates.

## Related research — Forest Guard visual AI

The visual smoke-classification component is documented in the companion public repository **[UAV Forest Smoke Classification](https://github.com/Qysser/UAV-Forest-Smoke-Classification)**. It investigates transfer learning, class weighting and ensemble learning using MobileNetV3-Small. The selected three-classifier weighted-probability ensemble achieved 87.43% accuracy on a pooled exploratory evaluation; overlapping test entries prevent independent validation. It is not integrated into the preserved ground-station field-trial release.

| Explore | Documentation |
|---|---|
| Research questions and project map | [Visual AI overview](https://github.com/Qysser/UAV-Forest-Smoke-Classification#1-research-questions) |
| Scientific model names and training lineage | [Model catalogue](https://github.com/Qysser/UAV-Forest-Smoke-Classification/blob/main/research/model-catalogue.md) |
| Experimental results and evidence | [Unified evaluation](https://github.com/Qysser/UAV-Forest-Smoke-Classification/tree/main/research/evidence/2026-12-11) |
| Component relationships | [Architecture diagrams](https://github.com/Qysser/UAV-Forest-Smoke-Classification/blob/main/docs/architecture.md) |
| Weather context | [Read-only weather prototype](https://github.com/Qysser/UAV-Forest-Smoke-Classification/tree/main/app/context) |

## Camera storage contingency — side experiment

When the ESP32-CAM microSD interface fails or an SD card is unavailable, the separate [ForestGuard Camera PSRAM experiment](https://github.com/Qysser/Side-Projects/tree/main/ForestGuard-Camera-PSRAM) explores temporary offline JPEG buffering in PSRAM and transfer to the laptop after Wi-Fi returns. This is a **resource-constrained fallback**, not a replacement for persistent storage. Images disappear on power loss or reset. The operator's 16 December field trial supplied camera previews after two reported flights, establishing physical use of the fallback, while original JPEGs, exact capture timing, storage limits in that flight and automatic sync remain to be verified. Its firmware and desktop integration are kept outside the preserved field-trial code on `main`.

## Active development

Development is tracked in the [phone locations, camera and wireless sensor branch](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/feature/mobile-sensors-smoke-review) and its [draft pull request](https://github.com/Qysser/Forest-Monitor-Ground-Air/pull/1). The field-trial code on `main` remains the reference implementation for the initial outdoor experiments.

### Activity log

| Date | Activity | Status | Evidence |
| --- | --- | --- | --- |
| Before 6 Dec 2026 | PIR alert, autonomous inspection route and return in two outdoor missions | Initial field trials | Preserved `main` field-trial code |
| 6 Dec 2026 | Independent S1 ESP32/PIR sends `MOTION` and `CLEAR` by Wi-Fi to laptop | Bench-verified; receiver does not command aircraft | [Wireless sensor test branch](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/feature/mobile-sensors-smoke-review/sensor_wifi_test) |
| 6 Dec 2026 | Phone sensor registration, camera media capture and smoke review | Development candidate; field validation pending | [Draft pull request #1](https://github.com/Qysser/Forest-Monitor-Ground-Air/pull/1) |
| 15 Dec 2026 | Camera PSRAM buffering explored as a contingency when microSD is unavailable | Bench-tested candidate; physical flight evidence below | [Separate side project](https://github.com/Qysser/Side-Projects/tree/main/ForestGuard-Camera-PSRAM) |
| 16 Dec 2026 | Two outdoor autonomous inspection/return sorties reported; camera previews recovered after manual sync | Operator observation; flight/image timing and landing offset need log verification | [Illustrated trial 03 report](https://github.com/Qysser/Forest-Monitor-Ground-Air/blob/evidence/field-trial-03-2026-12-16/evidence/field-trial-03-2026-12-16/README.md) · [archive summary #5](https://github.com/Qysser/Forest-Monitor-Ground-Air/issues/5) |

**Wireless test detail:** An S1 ESP32/PIR node powered independently of the laptop connected to a 2.4 GHz phone hotspot and sent repeated `MOTION` and `CLEAR` events to the standalone Python receiver over Wi-Fi. The receiver acknowledged events and suppressed a duplicate. This standalone receiver only logs sensor events; it does not command the aircraft.

**In development:** phone-based registration of sensor locations, optional camera capture near S1, video review, and smoke-model integration. These paths need their own physical validation before they can be described as a completed end-to-end wildfire detection system. See the draft pull request for implemented changes and limitations.

### Current goals

1. Register and independently verify each sensor location from a phone.
2. Connect wireless sensor alerts to the desktop workflow without altering the proven flight-trial release.
3. Validate airborne camera capture, media transfer and model assessment with real field data.
4. Measure alert-to-inspection latency, completion and energy use in repeatable trials.
5. Validate persistent automatic observation collection and database updates, including routine periods without alerts.
6. Measure data freshness, monitoring continuity and the frequency of exceptional human interventions.

Development tasks, known defects, side projects and longer-term research are tracked in the [Forest Guard project backlog](PROJECT_BACKLOG.md). Trial reports remain historical experiment records.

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

Close any other software holding `COM9` or `COM11`. Read [the original field-trial instructions](README_AR.txt) for the mission requirements and parameter checks. The document records the original experimental setup.

## Tests

```powershell
py -m unittest test_field_mission.py
```

The automated tests use mocked MAVLink connections.

## Repository hygiene

S1 coordinates are hard-coded in `app.py`, `engine.py`, and `field_mission.py`. Runtime logs, flight recordings, credentials, and local configuration files are excluded by `.gitignore`.

## Next research steps

Register multiple sensor locations through a phone, add wildfire-relevant air measurements and still-image capture, measure alert-to-evidence latency and energy use, and compare ground-only with ground-plus-air confirmation. Keep prospective features distinct from measured results.


## Integrated Forest Guard desktop

The shared application and its development roadmap are maintained in the [desktop integration branch](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/integration/forest-guard-desktop/desktop). This work integrates registered sensor observations, environmental context and the evaluated visual classification component while preserving this repository's independent research and engineering history.
