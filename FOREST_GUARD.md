# Forest Guard — active work register

Updated 2026-12-17 following the owner's review. [Previous detailed register](https://github.com/Qysser/Forest-Monitor-Ground-Air/blob/97be96060f7210aa0bd3d30de50fc967c3edc2c8/FOREST_GUARD.md). Routine operating checks are no longer separate owner tasks. No untested functionality is marked verified.

## Owner: physical evidence and hardware — current
- [ ] FG-01 Obtain original MicoAir H743 V2 ArduPilot DataFlash .BIN logs for 16 December sorties. Compare actual HOME/takeoff/landing, altitude, GPS, mode and battery where logged. Session “يا رب” was accidentally left recording; owner estimates about one hour of experiment activity, not flight time.  
  _Added: 2026-12-17 · Completed: —_
- [ ] FG-02 Identify exact second ESP32 model, available memory, interfaces, storage and power. See CAMERA_PSRAM.md.  
  _Added: 2026-12-17 · Completed: —_
- [ ] FG-03 Evaluate marked-pad precision landing (AprilTag/ArUco): stationary camera detection and measured landing-error baseline first; assess suitable vision hardware and safe fallback.  
  _Added: 2026-12-17 · Completed: —_
- [ ] FG-04 Add/calibrate wildfire-relevant ground and airborne environmental sensors; distinguish PIR motion, particles, gases and temperature/humidity; measure propwash effects.  
  _Added: 2026-12-17 · Completed: —_
- [ ] FG-05 Register multiple ground sensors in desktop maps; validate separate and simultaneous alerts in ground/simulation tests, then evaluate supervised prioritization and interruption behavior within approved flight boundaries.  
  _Added: 2026-12-17 · Completed: —_

## Assistant / software backlog — not owner action items
- [ ] FG-S01 Automatic onboard .BIN retrieval after verified landing/disarm and restored connection. Support log identity, retries, partial downloads, size/checksum, no overwriting, manual recovery and immutable archive tied to flight ID; verify on bench before release.  
  _Added: 2026-12-17 · Completed: —_
- [ ] FG-S02 Reconstruct actual GPS route, display planned versus observed track with timestamps, gaps, HOME and touchdown. Export CSV/GeoJSON and measured distance, airborne time, altitude and landing error; separate recording-session duration from flight time.  
  _Added: 2026-12-17 · Completed: —_
- [ ] FG-S03 Automatic AI postflight report. Compute deterministic metrics first; interpret environmental context, sensor events, images, model uncertainty, planned/actual route, link interruptions, battery if measured, anomalies and outcome. Include evidence IDs, timestamps, model version, missing data, review status and PDF/CSV/JSON export. Keep provisional when evidence incomplete.  
  _Added: 2026-12-17 · Completed: —_
- [ ] FG-S04 Persist device IP/ports, sensor IDs/locations and mission/camera settings; change only via Settings. Single explicit start workflow with readiness checks and visible connection states; do not bypass safety interlocks.  
  _Added: 2026-12-17 · Completed: —_
- [ ] FG-S05 Evaluate changing application heartbeat timeout from 5 to 10 seconds, with last-known/unknown state and reconnect tests. Do not change vehicle failsafes or assume this fixes physical connection cause.  
  _Added: 2026-12-17 · Completed: —_
- [ ] FG-S06 Maintain unified Control/Intelligence views, map markers, environmental freshness, photo archive, provenance and notification state; desktop sensor registration primary, phone registration optional/deferred. Preserve database/settings and local credential protection.  
  _Added: 2026-12-17 · Completed: —_
- [ ] FG-S07 Later automate photo sync after confirmed landing; preserve manual transfer, retries and verification. Camera work tracked separately.  
  _Added: 2026-12-17 · Completed: —_

## Later research
- [ ] FG-R01 Evaluate bounded onboard environmental decision-making under supervision: MicoAir remains flight-safety controller, auxiliary processor handles perception/analysis; compare simulated decisions before physical tests. Professor's offered reading pending; no name attribution without confirmation.  
  _Added: 2026-12-17 · Completed: —_
- [ ] FG-R02 Periodic patrols, environmental database and controlled ground-only versus ground-plus-air evidence comparison.  
  _Added: 2026-12-17 · Completed: —_
- [ ] FG-R03 Long-term ground node power/weatherproofing, LoRa/LoRaWAN or cellular; relay aircraft only if justified; docking/charging/solar.  
  _Added: 2026-12-17 · Completed: —_

## Completed / closed / procedural
- [x] Two field sorties and ground preparation reported complete by operator, 2026-12-16; scope is operator observation, not verified completion of all ground tests. [Evidence](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/evidence/field-trial-03-2026-12-16/evidence/field-trial-03-2026-12-16)
- [x] Digital evidence audit published 2026-12-17; onboard logs pending. [Report](https://github.com/Qysser/Forest-Monitor-Ground-Air/blob/evidence/field-trial-03-2026-12-16/evidence/field-trial-03-2026-12-16/digital-evidence/README.md)
- [x] S1 wireless events recorded 2026-12-16; range and multi-node reliability remain unmeasured.
- Routine pilot presence, physical inspection, reference mission, readiness checks and setting definitions remain procedures, not separate owner tasks or universal verified claims.
- Application tasks consolidated under FG-S01–S07; not marked implemented. Phone registration deferred.
