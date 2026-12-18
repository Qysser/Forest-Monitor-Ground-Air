# Forest Guard desktop — MicoAir SD camera candidate

The S1 aerial inspection panel is separate from the experiment recorder. Connect aircraft MAVLink, start the authenticated S1 Wi-Fi sensor listener, and register and verify S1. Explicitly enable one alert with an RC pilot and clear area. An authenticated new S1 motion event uploads and reads back the onboard mission: takeoff, seven waypoint and 30-second hold pairs, then RTL. The companion Lua script triggers a capture only when a hold becomes current, after arrival. GPS, arming parameters, Lua readiness and readback are checked before commanding arm. The RC pilot remains responsible for intervention.

The ESP32-CAM communicates with MicoAir over the proven UART link and saves JPEG/JSON pairs on MicoAir SD. After tracked RTL and disarm, the app downloads completed pairs through MAVFTP on the same telemetry connection. A manual download and local gallery are under Aircraft connection. The app preserves SD originals and may queue visual-only local AI. If telemetry drops before disarm is observed, reconnect after landing and download manually. This integration has unit tests, but no actual Windows/MicoAir MAVFTP validation or flight trial yet.

Enter the ESP32-CAM archive key once in Live Camera and use **Save key**, or enter it when starting or syncing a camera session. The application stores it locally under `data/camera_key.dpapi`, protected for the current Windows user account using DPAPI. Subsequent camera actions can leave the field blank; the key is never returned to the browser or written in `settings.json`, URLs or Git. Use **Forget key** to remove the local copy. If the Windows account or machine changes, enter it again. The camera archive still uses local HTTP, so only use a trusted network.

The saved-key behavior was tested with an OS-protection stub on the Linux development host. Actual Windows DPAPI behavior and camera communication must be checked on the user's laptop.

## Older experimental ESP32-CAM PSRAM transfer

The Live Camera dialog retains the earlier, separate PSRAM bench workflow. It can manually start the camera's independent offline timer and, after return, transfer buffered JPEGs into `data/captures/psram`. The physical MicoAir SD mission described above does not use this timer or camera Wi-Fi.

This release keeps the PSRAM transport inside `forestguard.py` so the existing Windows launcher can install it from its verified update channel. The launcher offers 1.4.5 on the next start; no file copying is required. Leave the app closed during installation. A local ground test must still verify Wi-Fi return and image sync before a flight.

The default timer is 120 seconds with a 10-second interval, producing up to 12 capture attempts, starting immediately when pressed. At the observed high-resolution bench photo sizes (about 139–152 KB) and the camera's logged 2,282,728-byte archive limit, about 15 photos fit if sizes remain similar; the 12-image setting leaves some room but is **not a capacity guarantee**. The first images after reboot may be lower resolution because the camera firmware starts at QVGA; set and verify the intended resolution after powering the aircraft camera. The timer knows neither takeoff time nor S1 arrival. It continues during Wi-Fi loss only while power remains stable. Never stop and sync until the aircraft has returned, since sync sends `/stop` to the camera.

Each imported image is saved and checked on the laptop before the camera receives an ACK. Use **Review saved photos** in the Live Camera dialog to open imported JPEGs even when analysis is off. Only analyzed results also appear in the visual results table; raw imports have their own durable photo gallery and observation context. The ESP32 firmware does not attach actual capture time or location, so imported images are **Visual Only**; no weather or S1 location is inferred from download time. A power reset before transfer erases the camera's PSRAM. Bench HTTP and archive provenance tests pass; the updated Windows interface and physical flight sequence still require validation. The separate [PSRAM firmware project](https://github.com/Qysser/Side-Projects/tree/main/ForestGuard-Camera-PSRAM) remains an experimental contingency.

The opening animation uses the existing Forest Guard mark, lasts about two seconds, and can be replayed from Settings. It does not delay network or device initialization and is skipped when reduced motion is requested.

The Observation archive panel shows the latest 10 visual records. Open archive retrieves older records from the existing SQLite database in groups of 10; it does not delete historical observations. The live state response now sends 10 visual records instead of 30.

## Earlier visual decision policy

The original E04 checkpoint, training evidence and weighted decision (5:3:1, threshold 0.35) are preserved. The new default is an exploratory D + Joint consensus policy: M02 is excluded from inference, each remaining classifier votes at 0.50, agreement yields smoke or no_smoke, disagreement yields uncertain. The displayed equal-weight mean is descriptive, not the decision rule. The original E04 policy remains selectable. Policy is saved locally and recorded for each result.

Retrospective analysis of the existing 5,808 pooled labelled entries, using saved individual hard predictions: 2,850 true smoke, 149 false smoke, 1,913 true no-smoke, 879 missed smoke, and 17 uncertain (15 smoke, 2 no-smoke). Relative to original E04 (335 false positives, 395 false negatives), this policy trades sensitivity for fewer false alarms. The pooled entries include duplicates across collections and are not an independent validation set. D and Joint share a feature extractor. This is a new decision policy, not retraining or evidence of improved generalisation.

Verified locally: Python and JavaScript syntax; agreement, disagreement and threshold cases; actual checkpoint inference and unchanged E04 outputs on one generated image; policy setting validation and database provenance. Physical Windows interface and field performance require validation.

Camera review: supplied HTTP server supports JPEG capture and streaming, but the supplied main sketch is a PIR serial sketch. No SD capture/synchronisation mechanism is established by these files. Camera firmware is not changed.
