# Forest Guard — project backlog and development plan

**Owner:** Abdul Mohaimen Raad · **Living document:** updated as evidence and implementation change.

This is the working list for the Ground–Air project, integrated desktop, visual-AI research and [PSRAM contingency project](https://github.com/Qysser/Side-Projects/tree/main/ForestGuard-Camera-PSRAM). It is deliberately separate from [field trial 03's historical record](https://github.com/Qysser/Forest-Monitor-Ground-Air/blob/evidence/field-trial-03-2026-12-16/evidence/field-trial-03-2026-12-16/README.md). Checkboxes refer to project work, **not** to tasks for readers of a trial archive. A completed checkbox needs evidence or a linked change; a proposed feature is not a measured result.

The `main` branch preserves the original flight-trial station. The later [desktop integration branch](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/integration/forest-guard-desktop/desktop) and [visual-AI repository](https://github.com/Qysser/UAV-Forest-Smoke-Classification) have distinct development histories. The operator reported two completed stadium sorties on 16 December 2026; the trial report contains the observational evidence and its limits.

## 1. Flight, return and evidence — current priorities

- [ ] Link the available onboard DataFlash logs, actual mission readback, HOME/takeoff/landing positions, GPS/compass status and RTL parameters for each reported sortie, with versions and timestamps. Issue #5 previously had a log-collection checkbox marked complete; no files or analysis are linked in that issue yet. Preserve any obtained logs and distinguish collection from analysis.
- [ ] Determine the measured landing offset on each sortie and its conditions before revising RTL or mission parameters. Record a defined launch/landing area and the actual touchdown location.
- [ ] Correlate aircraft onboard state with laptop MAVLink heartbeat/COM traces. Identify radio, USB, power or application causes of the recurring >5 s telemetry gaps.
- [ ] Preserve truthful live/last-known/unknown states during telemetry loss and test reconnection without assuming that an onboard mission finished or failed.
- [ ] Maintain the proven S1 mission as a reference: registered target, pre-arm readiness checks, takeoff, optional hold, local inspection loop and RTL. Compare future mission versions against the actual exported file and logs.
- [ ] Record event-to-mission acceptance, takeoff, first arrival within a defined target radius, inspection, return, landing and pilot intervention timestamps. Measure route/landing error and battery current/energy where instrumentation permits.
- [ ] Run repeated, matched ground and field tests with a responsible RC pilot and clear area. Use counts, conditions and uncertainty instead of a reliability percentage inferred from two sorties.
- [ ] Evaluate shorter hold/orbit duration only after image usefulness, actual position and battery consumption are measured.

## 2. ESP32-CAM, photo scheduling and storage

- [ ] Reproduce and explain HTTP 409 Conflict on camera timer start in a ground setup. Verify how an active timer/session is recognized and that failed camera setup refuses arming where required by the mission flow.
- [ ] Retain the original flight JPEGs, camera serial counters, actual dimensions, byte sizes, successful/failed attempts, timer settings and archive ACK trace. Map photos to a sortie or waypoint only when clocks/location evidence support that assignment.
- [ ] Save and reapply camera frame size and JPEG quality after power-up; remove the forced QVGA reset or make the chosen default explicit. Measure exposure, motion blur, vibration, orientation and PSRAM use with original images.
- [ ] Estimate S1 arrival from route distance, target speed, takeoff/climb time and an adjustable lead. Schedule the independent camera timer shortly before arrival; compare predicted and observed times from logs. The camera has no direct flight-controller arrival input.
- [ ] Calculate duration, interval and a capacity-aware image limit from observed JPEG sizes and the 2,282,728-byte logged image budget, reserving memory for capture and Wi-Fi. Show remaining budget, capture failures and why recording stopped.
- [ ] Verify capture through Wi-Fi loss, return and continuous camera power on the bench; document that PSRAM is volatile and resets erase unsynced photos.
- [ ] Implement/revalidate postflight archive sync after confirmed landing/disarm and camera Wi-Fi return: retries, progress, duplicate/partial transfers, verified local files before ACK, and manual recovery when landing state is unknown.
- [ ] Link imported photos to event/mission IDs and record provenance. Without verified capture time and camera position, keep the image Visual Only; do not attach weather or S1 coordinates from download time.
- [ ] Diagnose the board-side SD_MMC `0x107` and SPI mount failures separately. Windows readability does not establish a working ESP32-CAM SD interface. Reconsider durable SD or other storage only if mission duration/capacity requires it and hardware tests succeed.
- [ ] Future option: evaluate a flight-controller camera-trigger signal only after pin, voltage, timing and firmware checks on the bench. This is deferred; the present camera uses its independent timer.

## 3. Ground sensing, communications and safety of interpretation

- [ ] Keep S1's PIR message labelled **motion**, not wildfire detection. Document the physical sensor position, manually registered coordinates and source of each location.
- [ ] Validate authenticated wireless S1 MOTION/CLEAR receipt, acknowledgement, duplicate suppression, reconnect and stale-data status on actual Windows/hotspot hardware.
- [ ] Verify phone sensor registration, LAN reachability, browser location permission/HTTPS requirements and manual-map coordinate entry; test multiple registered sensors separately before authorizing any new dispatch source.
- [ ] Select and calibrate actual wildfire-relevant ground measurements (for example temperature/humidity, particles and appropriate gases). Establish reference labels, thresholds and false-alarm tests before fire claims.
- [ ] Measure ground-node power, connection reliability, deployment position and weatherproofing. Evaluate LoRa/LoRaWAN or cellular beyond phone-hotspot coverage only with a link and energy budget.
- [ ] Later: evaluate an airborne environmental payload, including weight, propwash, calibration and flight endurance. Photoelectric/infrared obstacle-sensing ideas require a separate suitability and safety assessment.

## 4. Unified Forest Guard desktop and data

- [ ] Keep one integrated application with Control and Intelligence views, clearly separate sensor, aircraft, camera and internet/weather connection states.
- [ ] Validate the distributed desktop 1.4.5 source and update channel on the user's actual Windows installation: launcher, dependency check, backup, file hashes, retained SQLite/settings/model, and local protection of the camera archive key.
- [ ] Validate camera live preview/reconnect, manual capture, PSRAM archive review and physical postflight sync independently of simulated HTTP tests.
- [ ] Check the geographic map, registered sensor markers and default 500 m weather zones on Windows. Explain unavailable map tiles/context rather than substituting an invented live aircraft marker.
- [ ] Implement/validate Visual Only, Geographic and Integrated analysis with source, location, capture date, model/policy version and provenance stored per result. Unlocated imports must not inherit a sensor's weather/location.
- [ ] Maintain experiment records of intended settings versus measured times, photos, flight outcome, intervention and measured battery data. Distinguish an unavailable measure from an estimate.
- [ ] Keep the photo gallery and older observation archive accessible after restart, including images for which AI analysis is disabled.
- [ ] Evaluate current weather freshness and historic fire-context acquisition as separate inputs. Only fuse contextual evidence after independent evaluation.
- [ ] Test alert presentation and phone notifications against the actual network/browser state; distinguish an open-page notification from a persistent system push service.
- [ ] Update distribution and branch documentation with each tested release. Keep private credentials, archive keys, local coordinates where sensitive, runtime logs and original image metadata under appropriate access controls.

## 5. Visual smoke AI research and evaluation

- [ ] Maintain [the AI research repository](https://github.com/Qysser/UAV-Forest-Smoke-Classification) as the source for datasets, training lineage, model packages, evaluation and claims. Do not report pooled exploratory E04 or D + Joint scores as independent field accuracy.
- [ ] Audit exact-image duplicates and training/test overlap; create a held-out, preferably site-separated final test untouched by threshold/model selection.
- [ ] Compare the original E04 weighted score, D + Joint consensus, individual heads and any proposed four-model vote on the same labelled cases. Report smoke recall, missed smoke, false alarms, uncertainty, calibration limits and inference latency.
- [ ] Obtain original UAV photographs and independent smoke/no-smoke labels for a field-relevant evaluation; stadium imagery alone cannot measure wildfire recognition.
- [ ] Record model/policy version and score separately from sensor/weather interpretation and operator decisions. Escalate unresolved disagreement for human review.
- [ ] Publish reproducible scripts, appropriate model artifact provenance, figures and limitations when licensing and file size permit.
- [ ] Later: assess secondary verification of negative image decisions with independent environmental evidence; onboard/edge inference only after hardware, memory, latency and energy measurements.

## 6. Academic evidence and dissemination

- [ ] Update the research manuscript to incorporate the December 2026 trial accurately, separating operator-observed flight, supplied previews, manually recovered images and unverified timestamp/location correlation.
- [ ] Agree the precise research question, baseline and scope with the supervisor. For an accepted Track 4 path, compare at least two controlled configurations with repeated measurements and report mean, spread and threats to validity.
- [ ] Build a reproducibility package: exact firmware/desktop versions, non-secret parameters, raw measurements or controlled access, scripts for tables/figures and clear rebuild instructions.
- [ ] Complete the 5–6-page IEEE-style paper and defence only with measured results and source-checked references. Prepare a concise professor-facing explanation of what is demonstrated, in development and future.
- [ ] Follow current opportunities for academic presentation, student competition and development support; verify dates and conditions before applying.

## 7. Later system research and side projects

- [ ] Periodic patrols in addition to sensor-triggered missions, with weather, readiness and battery-return reserve constraints evaluated against recorded flights.
- [ ] Persistent environmental database linking sensor event, flight, photo, prediction, location, time, provenance and confirmed outcome; measure freshness, completeness, duplicate rate and uptime.
- [ ] Compare ground-only alerts with ground-plus-air evidence and record false alarms, missed smoke, time-to-evidence, energy and required human interventions.
- [ ] Explore decision-making on an edge board from real environmental measurements, including hardware choices, power and explainable uncertainty.
- [ ] Evaluate a second communications relay aircraft only if measured terrain/range evidence warrants it.
- [ ] Long-term: autonomous dock/charging, solar or other sustainable ground power, maintenance scheduling and continuous operation. These are research targets, not current field-trial capabilities.
- [ ] Preserve the [PSRAM contingency](https://github.com/Qysser/Side-Projects/tree/main/ForestGuard-Camera-PSRAM) separately from the durable-storage question and update its bench/field status with evidence.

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
