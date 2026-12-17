# ESP32-CAM PSRAM — side-project tasks

Contingency image buffering, timed capture and transfer, separate from the primary flight-system list.

**Status key:** `[ ]` pending; `[x]` completed only after verification. Each item records its addition date, completion date and evidence. A blank completion date means the work has not been verified as complete. These files are working notes on a separate branch, not public project presentation pages.

## 2. ESP32-CAM, photo scheduling and storage

- [ ] Reproduce and explain HTTP 409 Conflict on camera timer start in a ground setup. Verify how an active timer/session is recognized and that failed camera setup refuses arming where required by the mission flow.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Retain the original flight JPEGs, camera serial counters, actual dimensions, byte sizes, successful/failed attempts, timer settings and archive ACK trace. Map photos to a sortie or waypoint only when clocks/location evidence support that assignment.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Save and reapply camera frame size and JPEG quality after power-up; remove the forced QVGA reset or make the chosen default explicit. Measure exposure, motion blur, vibration, orientation and PSRAM use with original images.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Estimate S1 arrival from route distance, target speed, takeoff/climb time and an adjustable lead. Schedule the independent camera timer shortly before arrival; compare predicted and observed times from logs. The camera has no direct flight-controller arrival input.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Calculate duration, interval and a capacity-aware image limit from observed JPEG sizes and the 2,282,728-byte logged image budget, reserving memory for capture and Wi-Fi. Show remaining budget, capture failures and why recording stopped.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Verify capture through Wi-Fi loss, return and continuous camera power on the bench; document that PSRAM is volatile and resets erase unsynced photos.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Implement/revalidate postflight archive sync after confirmed landing/disarm and camera Wi-Fi return: retries, progress, duplicate/partial transfers, verified local files before ACK, and manual recovery when landing state is unknown.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Link imported photos to event/mission IDs and record provenance. Without verified capture time and camera position, keep the image Visual Only; do not attach weather or S1 coordinates from download time.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Diagnose the board-side SD_MMC `0x107` and SPI mount failures separately. Windows readability does not establish a working ESP32-CAM SD interface. Reconsider durable SD or other storage only if mission duration/capacity requires it and hardware tests succeed.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Future option: evaluate a flight-controller camera-trigger signal only after pin, voltage, timing and firmware checks on the bench. This is deferred; the present camera uses its independent timer.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_

## Recorded technical observations

- SD_MMC mount returned `0x107`; the SPI SD test failed on the user's board. Exact cause unconfirmed.
- An earlier timer-start HTTP 409 Conflict stopped an attempted mission before arming.
- The observed flight photographs were manually imported; original JPEGs and per-frame capture metadata are not yet in the GitHub evidence archive.
- The camera firmware forces QVGA during setup. Bench image budget was 2,282,728 bytes; flight JPEG sizes are unverified.
