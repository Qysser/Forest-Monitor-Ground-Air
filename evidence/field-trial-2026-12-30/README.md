# ForestGuard — 30 December 2026 field validation

**Status:** Successful partial engineering field demonstration; development paused for the academic report and presentation. Not a complete mission acceptance test or operational wildfire validation.

## Evidence and outcome

The operator reports that the final outdoor field test achieved its principal objective and ended early as battery energy was exhausted. The onboard diagnostic trace independently establishes an accepted TEST1511 plan, AUTO activity, arrival at HOLD 3, six successive successful automatic camera transactions, then failure of the seventh during its body transfer and a stop at the programmed hold ceiling. The trace records the software stop reason, not a voltage measurement or a battery failsafe event. No corresponding DataFlash BIN or continuous radio telemetry was supplied, so battery causality, full route, return/landing outcome for this specific sortie and flight duration cannot be independently established.

Six supplied paired metadata records identify `onboard_arrival`, HOLD index 3, sequential ordinals 1–6, valid 3D GPS and complete camera transactions; six supplied WebP exports fully decoded at 1024 × 768. These are exported previews, not the original JPEG bytes, so their checksums cannot validate the original on-card JPEG. The seventh JPEG is demonstrably truncated and has no supplied matching completion metadata; exclude it from any image analysis or success count.

| Capture ID | Onboard JPEG bytes (JSON) | CAPTURE to PHOTO OK (s) | Write (s) | Verify (s) | GPS fix age at ACK (ms) |
|---|---:|---:|---:|---:|---:|
| 100073 | 32,827 | 9.704 | 6.740 | 2.665 | 67 |
| 100074 | 48,862 | 13.879 | 9.867 | 3.941 | 162 |
| 100075 | 50,991 | 14.491 | 10.304 | 4.096 | 77 |
| 100076 | 35,449 | 10.261 | 7.343 | 2.847 | 164 |
| 100077 | 48,555 | 13.900 | 9.918 | 3.909 | 59 |
| 100078 | 47,228 | 13.496 | 9.612 | 3.794 | 197 |
| 100079 | incomplete | 4.913 to FAIL | — | — | — |

Six completed transactions: 263,912 original JPEG bytes reported by metadata; mean CAPTURE-to-PHOTO OK 12.622 s (range 9.704–14.491 s). First CAPTURE to sixth PHOTO OK: 78.850 s, including inter-image gaps. These are onboard camera/SD timings, **not** MAVFTP download or inference latency. Capture ACK in the six JSONs ranges 17–185 ms. The separate earlier ground tests confirmed PC retrieval, image import and local AI analysis; the final field bundle does not contain per-image classifier scores. This is not a fire/smoke field detection test.

## Representative supplied image exports

![FG_100074: field image](FG_100074.webp)
![FG_100078: field image](FG_100078.webp)

The remaining four complete previews, six unmodified JSON records, the truncated seventh JPEG, both original diagnostic traces and the exact installed Lua are preserved in the owner's private evidence register. Exact GPS coordinates and GPS timestamps are not reproduced here. Public previews depict the field and surrounding buildings; no GPS metadata is embedded in the supplied WebP files.

## Software baseline and earlier failure

- [Pinned distribution 1.5.11](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/f7a81e2321e7b6fb8ae52a48f25a63c25553ae04) / [unchanged update-channel baseline](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/dd86025f0144d8b192e2f7e7c894e8d56d68b134).
- Installed Lua SHA-256: `cd0e79617b65b7d7104a099f3e6b95c85868728bae1c43bf32bfa8d92d2125d4`, exact match to the 1.5.11 candidate source. DYN2 at 230400 baud, chunk size 512, resolution 1024 × 768.
- [Prior 1.5.10 trace](FGD_04280982.txt) failed after attempting decimal-suffixed ID 100058.0. The [1.5.11 trace](FGD_10587477.txt) shows canonical integer IDs and six completed camera transactions after the fix. This supports the regression diagnosis; it does not establish complete safety or autonomy.
- Trace filename ID 10587477 differs from JSON numeric mission_id 10587480.0; the Lua numeric JSON serializer uses tostring, so formatting/precision is a plausible explanation, not independently established. Correlation here rests on matching capture IDs, HOLD, ordinals and timings. Treat mission ID serialization as an unresolved reproducibility issue.
- GPS is the flight controller's estimate at camera acknowledgement, not verified exposure position or target geolocation. No exact UTC exposure time verified.

## Research freeze and outstanding work

Freeze 1.5.11 for documentation only; preserve the updater's immutable payload, launcher backups and previous branches. No changes to flight or camera code, firmware, parameters or failsafes. Prior telemetry dropouts, compass/EKF warnings, missing current BIN logs, battery measurement/energy limits, incomplete seventh capture, full mission coverage, repeatability and independent field AI evaluation remain open. No safety approval or additional flight is implied. Future research: visual-marker precision landing (AprilTag/ArUco candidate), wireless charging feasibility, onboard decision-making with independent flight-safety controls, embedded visual inference and visual/environmental fusion. These are proposals, not accomplished features.

[Visual AI research and evaluation](https://github.com/Qysser/UAV-Forest-Smoke-Classification) · [Archive index](../../docs/archive/INDEX.md) · [1.5.11 release notes](../../docs/FORESTGUARD_1.5.11_RELEASE.md).
