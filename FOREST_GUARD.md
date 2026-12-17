# Forest Guard — aircraft, sensors and desktop tasks

Physical ground–air system, flight reliability, sensor network, integrated desktop and long-term autonomy.

**Status key:** `[ ]` pending; `[x]` completed only after verification. Each item records its addition date, completion date and evidence. A blank completion date means the work has not been verified as complete. These files are working notes on a separate branch, not public project presentation pages.

## 1. Flight, return and evidence — current priorities

- [ ] Link the available onboard DataFlash logs, actual mission readback, HOME/takeoff/landing positions, GPS/compass status and RTL parameters for each reported sortie, with versions and timestamps. Issue #5 previously had a log-collection checkbox marked complete; no files or analysis are linked in that issue yet. Preserve any obtained logs and distinguish collection from analysis.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Determine the measured landing offset on each sortie and its conditions before revising RTL or mission parameters. Record a defined launch/landing area and the actual touchdown location.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Correlate aircraft onboard state with laptop MAVLink heartbeat/COM traces. Identify radio, USB, power or application causes of the recurring >5 s telemetry gaps.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Preserve truthful live/last-known/unknown states during telemetry loss and test reconnection without assuming that an onboard mission finished or failed.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Maintain the proven S1 mission as a reference: registered target, pre-arm readiness checks, takeoff, optional hold, local inspection loop and RTL. Compare future mission versions against the actual exported file and logs.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Record event-to-mission acceptance, takeoff, first arrival within a defined target radius, inspection, return, landing and pilot intervention timestamps. Measure route/landing error and battery current/energy where instrumentation permits.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Run repeated, matched ground and field tests with a responsible RC pilot and clear area. Use counts, conditions and uncertainty instead of a reliability percentage inferred from two sorties.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Evaluate shorter hold/orbit duration only after image usefulness, actual position and battery consumption are measured.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_

## 3. Ground sensing, communications and safety of interpretation

- [ ] Keep S1's PIR message labelled **motion**, not wildfire detection. Document the physical sensor position, manually registered coordinates and source of each location.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Validate authenticated wireless S1 MOTION/CLEAR receipt, acknowledgement, duplicate suppression, reconnect and stale-data status on actual Windows/hotspot hardware.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Verify phone sensor registration, LAN reachability, browser location permission/HTTPS requirements and manual-map coordinate entry; test multiple registered sensors separately before authorizing any new dispatch source.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Select and calibrate actual wildfire-relevant ground measurements (for example temperature/humidity, particles and appropriate gases). Establish reference labels, thresholds and false-alarm tests before fire claims.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Measure ground-node power, connection reliability, deployment position and weatherproofing. Evaluate LoRa/LoRaWAN or cellular beyond phone-hotspot coverage only with a link and energy budget.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Later: evaluate an airborne environmental payload, including weight, propwash, calibration and flight endurance. Photoelectric/infrared obstacle-sensing ideas require a separate suitability and safety assessment.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_

## 4. Unified Forest Guard desktop and data

- [ ] Keep one integrated application with Control and Intelligence views, clearly separate sensor, aircraft, camera and internet/weather connection states.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Validate the distributed desktop 1.4.5 source and update channel on the user's actual Windows installation: launcher, dependency check, backup, file hashes, retained SQLite/settings/model, and local protection of the camera archive key.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Validate camera live preview/reconnect, manual capture, PSRAM archive review and physical postflight sync independently of simulated HTTP tests.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Check the geographic map, registered sensor markers and default 500 m weather zones on Windows. Explain unavailable map tiles/context rather than substituting an invented live aircraft marker.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Implement/validate Visual Only, Geographic and Integrated analysis with source, location, capture date, model/policy version and provenance stored per result. Unlocated imports must not inherit a sensor's weather/location.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Maintain experiment records of intended settings versus measured times, photos, flight outcome, intervention and measured battery data. Distinguish an unavailable measure from an estimate.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Keep the photo gallery and older observation archive accessible after restart, including images for which AI analysis is disabled.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Evaluate current weather freshness and historic fire-context acquisition as separate inputs. Only fuse contextual evidence after independent evaluation.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Test alert presentation and phone notifications against the actual network/browser state; distinguish an open-page notification from a persistent system push service.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Update distribution and branch documentation with each tested release. Keep private credentials, archive keys, local coordinates where sensitive, runtime logs and original image metadata under appropriate access controls.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_

## 7. Later system research and side projects

- [ ] Periodic patrols in addition to sensor-triggered missions, with weather, readiness and battery-return reserve constraints evaluated against recorded flights.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Persistent environmental database linking sensor event, flight, photo, prediction, location, time, provenance and confirmed outcome; measure freshness, completeness, duplicate rate and uptime.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Compare ground-only alerts with ground-plus-air evidence and record false alarms, missed smoke, time-to-evidence, energy and required human interventions.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Explore decision-making on an edge board from real environmental measurements, including hardware choices, power and explainable uncertainty.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Evaluate a second communications relay aircraft only if measured terrain/range evidence warrants it.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Long-term: autonomous dock/charging, solar or other sustainable ground power, maintenance scheduling and continuous operation. These are research targets, not current field-trial capabilities.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Preserve the [PSRAM contingency](https://github.com/Qysser/Side-Projects/tree/main/ForestGuard-Camera-PSRAM) separately from the durable-storage question and update its bench/field status with evidence.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_

## Open technical observations linked to trial 03

| Observation | Status / uncertainty | Work area |
| --- | --- | --- |
| SD_MMC `0x107` and SPI mount failure | Board-side cause unconfirmed | Camera storage |
| HTTP 409 on an earlier timer start | Pre-arm refusal observed; active-state cause unconfirmed | Camera state and dispatch |
| About ten observed photos, 12 numbered previews | Default 120 s/10 s permits 12 attempts; actual storage and failures unmeasured | Capture schedule/capacity |
| Small/unclear supplied previews | WebP derivatives; firmware's forced QVGA and blur factors need original JPEG checks | Camera settings and optics |
| Repeated laptop telemetry loss | App >5 s heartbeat rule known; physical cause unconfirmed | MAVLink/link state |
| Landing offset in two reported sorties | HOME/RTL/GPS/compass and coordinates need correlation | Flight safety/position |
| Manual postflight photo import | Automatic sync not established in the observed trial | Camera/Wi-Fi/archive |

This table identifies engineering work; [the field-trial archive](https://github.com/Qysser/Forest-Monitor-Ground-Air/issues/5) remains a record of what happened, not a task assignment to its readers.

## Completed field record

- [x] Operator reported two completed stadium inspection/return sorties and supplied photo previews on 16 Dec 2026.  
  _Added: 2026-12-17 · Completed: 2026-12-16 (operator observation) · Evidence: [field archive](https://github.com/Qysser/Forest-Monitor-Ground-Air/issues/5)_
- [x] Converted trial 03 report to an observation archive without an action checklist.  
  _Added: 2026-12-17 · Completed: 2026-12-17 · Evidence: [illustrated report](https://github.com/Qysser/Forest-Monitor-Ground-Air/blob/evidence/field-trial-03-2026-12-16/evidence/field-trial-03-2026-12-16/README.md)_
