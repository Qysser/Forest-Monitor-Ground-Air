# Onboard DataFlash validation — Field trial 03

**Date of trial:** 2026-12-16. **Audit:** 2026-12-18. **Platform:** MicoAir H743 V2, ArduCopter 4.6.2 (1ebd4d99).

Two original DataFlash BIN logs supplied by the operator were identified in an archive containing 32 BIN files. Both match the two AUTO-confirmed laptop attempts on December 16. The onboard records confirm takeoff, waypoint progression, RTL, landing and disarm for both sorties. A separate third mission attempt was refused before arming in the desktop record. These are two completed observed sorties, not a population reliability estimate.

## Quantitative results
| Metric | Flight 1 | Flight 2 |
|---|---:|---:|
| Airborne duration (s) | 115.042 | 114.168 |
| Horizontal GPS track length (m) | 184.909 | 185.801 |
| Maximum estimated relative HOME altitude (m) | 16.287 | 15.452 |
| Maximum GPS horizontal speed (m/s) | 10.074 | 10.127 |
| Battery counter increase (mAh) | 183.950 | 193.153 |
| Energy counter increase (Wh) | 2.735 | 2.794 |
| Minimum logged battery voltage (V) | 14.570 | 14.238 |
| Maximum logged current (A) | 8.238 | 8.516 |
| GPS samples | 575 | 571 |
| POS samples | 1151 | 1141 |
| Satellite count range | 21–25 | 24–28 |
| HDop range | 0.54–0.62 | 0.51–0.61 |
| Estimated HOME-to-landing displacement (m) | 0.232 | 0.350 |

The two intervals total 229.210 s and approximately 370.710 m. The displacement is the onboard position estimate at the land-complete event, not an independently surveyed touchdown point; it does not refute the operator's reported visual displacement. Battery readings require calibration to be treated as independently validated physical measurements.

## Verification method
The FMT-described binary records were parsed directly from the two original files; parsing reached EOF without skipped bytes. Airborne duration uses the autopilot event interval EV 28 (NOT_LANDED) to EV 18 (LAND_COMPLETE); both logs also contain EV 11 (DISARMED). Horizontal distance sums adjacent valid GPS instance 0 fixes with status >=3 using a local equirectangular approximation; maximum speed is the recorded GPS Spd. Relative altitude is the maximum POS.RelHomeAlt in the interval. Energy and charge are differences of BAT.EnrgTot and BAT.CurrTot between first and last samples in the interval. HOME-to-landing displacement uses ORGN Type 1 and the nearest POS sample at EV18. UTC date was cross-checked from GPS week/milliseconds (18-second GPS–UTC offset) against the desktop evidence. Reference: [ArduPilot event definitions](https://ardupilot.org/copter/docs/common-downloading-and-analyzing-data-logs-in-mission-planner.html), [log message definitions](https://ardupilot.org/copter/docs/logmessages.html).

## Operational findings
Both logs contain mission-reached messages through the last inspection waypoint, an RTL message, a landing-complete event, and disarm. Both also record GCS failsafe while continuing AUTO. This independently resolves the desktop's unknown outcome, not the underlying communications problem. There is no independent proof of camera capture time, image-to-sortie assignment, detection performance, radio-controller stick inactivity, or unattended safety.

## Provenance and privacy
See [source fingerprints](source_manifest.csv), [summary data](flight_summary.csv) and [event presence](event_presence.csv). The raw BINs contain precise location, hardware identifiers and parameters; they are retained in a private local evidence package supplied to the owner, not uploaded to this public branch by this audit. The 30 remaining BINs and other archive files are not evaluated here. Original camera JPEGs remain pending.
