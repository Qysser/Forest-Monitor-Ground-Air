# MicoAir ↔ ESP32-CAM image transfer — bench record (18 December 2026)

## Purpose and setup

This bench experiment tested whether the ArduPilot flight controller could command an ESP32-CAM to capture a still image, retrieve its JPEG over a wired UART link, verify the transfer and store the image and contextual metadata on the flight controller's microSD card. The aircraft did **not** fly during this experiment.

- Flight controller: MicoAir H743 V2, ArduCopter 4.6.2.
- Camera controller: ESP32-CAM, firmware FG1 revision with recent-frame buffering and automatic exposure, gain and white balance.
- Link: UART4 on the flight controller, 115200 baud, ArduPilot Scripting serial protocol 28; the ESP replies on its UART0. The Lua bridge uses the first Scripting serial port, which is not an alias for SERIAL4.
- Trigger used in this bench test: changing `SCR_USER1` to a new positive image ID through Mission Planner.
- Storage: paired `FG_<ID>.jpg` and `FG_<ID>.json` files under `APM/scripts/` on the flight controller's microSD card. This is local storage, not automatic laptop retrieval.

## Observed sequence

The Lua bridge issued a capture request; the ESP acknowledged a JPEG frame and its byte count, then returned numbered binary chunks. The receiver checked each chunk, verified JPEG boundaries and the whole-image Adler-32 value, closed the JPEG, reread the saved file from microSD and checked it again before writing the completion metadata. A `SAVED ... JPG+JSON` message follows successful completion and release of the camera frame.

| Image ID | Evidence available | Interpretation |
| --- | --- | --- |
| 1–3 | Earlier `SAVED` messages and paired metadata, but severely underexposed images | Transfer and storage worked; the camera frame quality needed correction. |
| 4 | `ESP READY 4 94661B`; operator reports a successful image after the camera firmware change | Capture response confirmed; the excerpt supplied here does not include its `SAVED` line. |
| 5 | `ESP READY 5 157914B`; operator reports that this attempt did not finish | Reason unknown from the supplied excerpt. A short wait is a possibility, not a confirmed cause. |
| 6 | `ESP READY 6 159712B`, followed by `SAVED 6 159712B JPG+JSON`; matching JSON has `complete: true` | End-to-end capture, transfer, SD readback and paired metadata confirmed for this image. |
| 7 | `ESP READY 7 159281B`; supplied JSON identifies image 7 and has `complete: true`; operator reports success | Paired file supports completion; the supplied message excerpt stops before its `SAVED` line. |

For images 6 and 7, metadata reports 1600 × 1200 pixels and JPEG quality setting 10. The larger JPEG byte counts relative to the earlier ~39 KB dark frames are consistent with more visible image detail; byte count alone does not measure optical quality. The operator reports that the recent images are visually much clearer.

## Result and scope

This establishes a working **bidirectional bench integration**: the flight controller can instruct the ESP32-CAM, receive a photograph, check it and preserve the JPEG with a JSON sidecar on its own SD card. It is a substantive integration milestone for Forest Guard. The bench evidence does not establish an industry first, flight performance, unattended mission-triggered capture, GPS geotagging, or automatic photo delivery to the laptop.

The supplied JSON records GPS fix type 1, with latitude, longitude and altitude null. Therefore these bench images are not geotagged. The metadata samples the flight controller near the camera acknowledgement and does not claim to be an exact exposure location. A recurring `PreArm: Battery 1 low voltage failsafe` was present; no flight validation is claimed while it remains.

The camera firmware change addressed a plausible stale-frame/automatic-exposure issue. Improvement was observed by the operator, but the cause of the image-5 interruption and the reliability of repeated unattended capture remain open. Subsequent development can connect capture to mission timing, maintain unique file IDs, correlate valid position/time with each exposure, and automate post-flight transfer. These are engineering directions, not achievements asserted by this bench record.

No personal photographs or image files are included in this repository record.