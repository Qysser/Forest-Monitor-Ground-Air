# FG-EXP-2026-12-16 | Ground–air field experiment — digital evidence

> **18 December update:** [Onboard DataFlash validation](../onboard-dataflash/README.md) resolves both previously unknown flight outcomes. This application-only audit is preserved as the earlier evidence layer.

**Forest Guard • Field trial 03 (provisional numbering) • 16 December 2026**

## Executive summary
Retrospective examination of the operator's original application SQLite database establishes a sensor-triggered physical mission sequence beyond the previously supplied image previews. Three mission attempts, three successful mission readbacks, two AUTO-mode confirmations, two takeoff messages with subsequent in-flight yaw alignment, and twelve registered camera imports were recorded. One attempt was refused with HTTP 409 before arming. Telemetry was lost during both AUTO-confirmed attempts, so neither landing nor full mission completion is independently established by the laptop records. The operator separately reported two completed sorties. This is a feasibility case study, not a measured flight-success rate or wildfire-detection validation.

## Provenance and scope
- Source: operator-supplied `environment.sqlite3`, SHA-256 `90483202fbb56b81373cdd23f452d5742d188c16dbdfbd2067525c1a503a5100`. SQLite integrity check: ok. This fingerprint identifies the supplied snapshot, not an independently authenticated recording.
- Session: original label “يا رب”; operation ID `6ebef216c66d4c0288da47fb89c6fcdb`; status COMPLETED. Start 2026-12-16T06:30:07.152635Z; end 2026-12-16T12:22:17.627315Z. Duration 21130.474680 s (5 h 52 min 10.475 s). All archived timestamps are UTC; Romanian local time is UTC+2.
- App-event extraction interval: session start through the corresponding experiment_completed event at 12:22:17.635936Z (8.621 ms after database end). 286 app events. This is a time-window association, not a foreign-key attribution of every event.
- The recording duration is not airborne time. COMPLETED is an operator-entered recording outcome, not autopilot landing confirmation.
- Source tables: operation_records, app_events, wireless_events, weather_observations, event_weather_context, camera_psram_imports, observation_context, visual_results, energy_readings. Public extracts omit exact coordinates, network settings, user paths, private keys and unrelated sessions.

**Operator clarification (17 December 2026):** The experiment recorder was inadvertently left active after the practical activity ended. The operator estimates that the actual experimental activity lasted about one hour; this is a retrospective estimate, not a measured flight duration or a verified end time. The 5 h 52 min database session is retained unchanged for provenance. Events extracted across that entire session, including weather samples, must not all be attributed to airborne activity. Individual sortie durations and actual route remain pending onboard DataFlash logs.

## Results
| Metric | Recorded value | Interpretation |
|---|---:|---|
| Application events | 286 | Time-window rows, not independent trials |
| S1 motion / clear | 27 / 26 | 53 matching wireless-event records; PIR motion is not a fire measurement |
| Mission starts / verified readbacks | 3 / 3 | Includes refused attempt |
| AUTO confirmations / takeoff messages | 2 / 2 | Evidence of progression, not completion |
| Explicit mission abort | 1 | Camera timer HTTP 409 Conflict |
| Aircraft errors | 7 | Six lost-heartbeat messages and one COM device disconnected error |
| Flight-log messages | 124 | Includes repeated state reports; not a continuous trajectory |
| Camera imports | 12 | Unique registered original-JPEG digests, linked to this operation |
| Weather requests | 58 | 4 stored, 53 unchanged, 1 unavailable |
| Energy measurements | 0 | No measured battery consumption |
| Camera imports with visual classification | 0 | No smoke-classification result for the twelve camera images |

## Configuration discrepancy
The operation form recorded 5 m height and 120 s hold. Application mission enable records instead show a 15 m commanded altitude and 25 s configured hold. These are configuration values, not achieved measurements. The camera timer was configured for 120 s / 10 s intervals. No actual hover duration, flight altitude, image capture times or actual path can be inferred from these settings.

## Evidence interpretation
The initial attempt was refused after readback due to a camera timer conflict. Two subsequent attempts reached AUTO, produced takeoff messages and in-flight yaw-alignment messages, then lost telemetry. No corresponding completion event or reached-waypoint confirmation is present. The operator's prior report of both returns and landings remains observational evidence, pending onboard ArduPilot DataFlash logs.

Twelve images were registered in the database with distinct SHA-256 digests and operation-linked observation IDs; they lack capture time and position. The original JPEG bytes were not supplied in this audit, so the recorded digests cannot yet be independently checked. The existing WebP previews are derivatives, not those JPEGs. A separate manually imported diagram was classified no_smoke during the session; it is not flight evidence and is excluded from camera-performance metrics.

Four Open-Meteo weather samples were newly stored; they are external weather context, not onboard measurements. The environmental-refresh log used historical observation dates, not live UAV environmental measurements. The runtime log contains four WinError 10053 exceptions and a timeout chain; it lacks timestamps linking these exceptions to individual sorties. The telemetry installation log confirms pymavlink 2.4.50 installation, not flight execution.

## Public evidence files
- [Event counts](event_counts.csv): complete aggregation of the 286 events.
- [Camera manifest](camera_manifest.csv): recorded original-file digests and IDs, not rehashed JPEGs.
- [Weather observations](weather_observations.csv): selected actual database rows, coordinates omitted.

- [Event excerpts](event_excerpts.csv): 25 selected unmodified source messages, not the complete event stream.
- [Reproduction script](reproduce.py): read-only extraction of counts, image manifest and weather rows from the exact fingerprinted source snapshot. Source database is retained privately; CSV ordering may differ for tied counts.

## Scientific limitations and next evidence
Obtain the original flight-controller .BIN logs for each sortie and original JPEGs. Verify mission completion, GPS track, actual altitude, return/landing offset and flight duration from onboard telemetry. Hash original JPEGs against the manifest; do not infer capture time or location from import time. No fire, smoke-detection accuracy, battery consumption or end-to-end reliability claim is supported by this session.

See the [earlier field-trial narrative and previews](../README.md) for operator observations. The database findings supplement rather than replace them.
