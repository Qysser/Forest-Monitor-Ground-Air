# Forest Guard — field trial 03 (16 December 2026)

**Operator:** Abdul Mohaimen Raad · **Site:** an outdoor stadium · **Status:** two successful sorties reported by the operator; supporting flight and original-image logs still to be reconciled.

This page records what was attempted, what was observed, what the supplied evidence supports, and what remains unverified. “Trial 03” is the provisional label used by the operator; the numbering of earlier trials has not been independently reconciled. The first ten images and the later twelve numbered images are chat-provided WebP previews, not original camera JPEGs. They must not be used to assert a capture time, flight phase, GPS position, or image quality at the original resolution.

## Research idea and test objective

Forest Guard links a registered ground observation to an aircraft inspection of that location. In the intended system, a ground sensor reports an event, the desktop station selects its registered coordinates, an ArduPilot mission visits the area and returns, and a camera provides visual evidence for later review and smoke assessment. The current S1 sensor is **PIR motion**, a repeatable demonstration trigger; it does **not** detect fire. The objective of this field trial was to observe the physical inspection/return sequence and recover photographs despite loss of camera Wi-Fi during flight. It was not a wildfire-detection accuracy test.

The preserved [initial field-trial implementation on `main`](https://github.com/Qysser/Forest-Monitor-Ground-Air) and the [later integrated desktop 1.4.5 candidate](https://github.com/Qysser/Forest-Monitor-Ground-Air/blob/integration/forest-guard-desktop/desktop/distribution/README.md) are distinct code lines. The latter documents a one-alert S1 mission with takeoff, optional hold, six local inspection points and RTL, plus an independent camera timer. The exact build, settings and onboard mission used in each of the two reported sorties still require log/mission-file confirmation.

## System map

```mermaid
flowchart TD
    S["Registered S1 · PIR event"] --> G["Desktop · safety checks and mission upload"]
    G --> M["Autopilot · takeoff, S1, inspection, RTL"]
    G --> T["ESP32-CAM · separate timed capture"]
    T --> P["Volatile PSRAM JPEG buffer"]
    M --> L["Return and landing · operator observed"]
    P --> Y["Manual photo sync to laptop · observed"]
    L -.-> R["Automatic sync after verified landing · planned"]
    R -.-> Y
    Y --> V["Image review and event record"]
    V -.-> A["Validated smoke + environmental assessment · future"]
```

Solid arrows describe the documented architecture or operator-observed steps, **not** a timestamp-verified causal trace of this trial. Dashed arrows are the next integration goals. The camera has no arrival signal or data line from the flight controller; its timer cannot identify S1 by itself. Ground telemetry and camera Wi-Fi are separate links.

## Preparation and chronological account

1. **Storage obstacle:** On the user's AI Thinker ESP32-CAM, SD-only mounting failed in both SD_MMC and SPI trials; SDMMC reported `sdmmc_init_ocr: send_op_cond (1) returned 0x107`. The card was readable on a computer. The exact board/card/power/interface cause was not established; no claim that the card itself is defective follows.
2. **Contingency:** The separate [PSRAM camera project](https://github.com/Qysser/Side-Projects/tree/main/ForestGuard-Camera-PSRAM) was used to buffer JPEGs temporarily while the camera remains powered. A bench log showed 4,194,304 bytes of PSRAM and a 2,282,728-byte image-storage limit. Earlier high-resolution bench frames were roughly 139–152 KB. These numbers do not establish the size of the original flight JPEGs.
3. **Camera/network setup:** The camera joined the local hotspot and its archive route used a private key. The key is intentionally absent from this public record. The desktop 1.4.5 candidate can start the timer and import/acknowledge stored photos. An earlier attempted mission stopped **before arming** when the timer start returned HTTP 409 Conflict; this refusal must not be confused with the later reported completed sorties. The cause of the conflict has not been proved.
4. **Flight observation:** The operator reports two outdoor autonomous sequences: departure, travel toward the selected observation area, a hold/orbit, return and landing. The orbit was visibly effective but took longer than desired. Both landings appeared displaced from the takeoff point. Aircraft-to-laptop telemetry disconnected intermittently; one visible application message reported that aircraft heartbeat was lost or the onboard mission outcome was unknown.
5. **Images after return:** The operator recovered and shared photographs, but had to request the photo import manually. Ten initial previews and twelve later numbered previews `FG_0000`–`FG_0011` were supplied. They show the stadium, track, surroundings and ground, including aerial viewpoints. The two sets may overlap; they are **not** evidence of 22 distinct original captures. No original JPEG headers, capture timestamps, GPS tags, or one-to-one assignment to the two sorties have been verified.

## Results and evidence boundaries

| Question | Observed result | Remaining evidence needed |
| --- | --- | --- |
| Did the aircraft inspect and return? | Operator reports two completed takeoff → observation/hold-orbit → RTL → landing sorties. | Onboard DataFlash logs, mission readback, times, path and disarm state for each sortie. |
| Did the camera obtain images? | Twelve named camera previews plus ten earlier previews were shared after the field work. | Original JPEGs, camera serial counter, file dimensions/sizes, capture attempts and any failed frames. |
| Were photographs taken at S1? | Some previews are visibly aerial; precise phase is unknown. | Synchronized camera and autopilot times, estimated arrival and image order. |
| Did the photographs sync automatically? | The operator used manual sync. | Desktop sync/HTTP trace, Wi-Fi reconnection and archive ACK sequence. |
| Was the landing accurate? | Offset from the takeoff point was observed twice. | Logged HOME, GPS/compass quality, RTL parameters and landing coordinates. |
| Was the aircraft telemetry stable? | Repeated laptop disconnects were reported. The desktop currently treats a heartbeat gap over 5 s as link loss. | Heartbeat/COM/radio/power trace and correlation with onboard flight logs. |
| Did the system detect a fire? | No fire or smoke confirmation was tested in this stadium trial. | Separate labelled data, independently evaluated model and an end-to-end event record. |

### Why the photo count was limited

The desktop timer defaults to **120 s** with a **10 s** interval, giving up to **12 capture attempts** if it begins promptly and each attempt succeeds. At earlier 139–152 KB high-resolution bench sizes, the logged 2,282,728-byte image budget suggests roughly 15 such photos might fit, leaving little margin; actual count depends on JPEG size and memory used by camera/Wi-Fi. The observed twelve numbered previews do **not** prove that PSRAM filled. A power reset before acknowledged transfer would erase the volatile archive.

### Image clarity and settings

The current camera setup forces **QVGA** after initialization, so changing resolution temporarily does not persist across power cycles. The supplied numbered chat previews are 320 × 240 WebP derivatives; their blur and dimensions cannot by themselves quantify the original JPEG quality. Check saved firmware resolution/JPEG quality, actual JPEG dimensions, light/exposure, camera orientation, vibration and motion blur before drawing a conclusion.

## Problems, priorities and verification plan

### P0 — before treating another flight as validated

- [ ] Preserve the **original** JPEGs and aircraft DataFlash logs, mission/parameter exports, desktop event and heartbeat/COM trace, camera serial log, and exact app/firmware versions. Keep the two sorties separate.
- [ ] Investigate the two landing offsets using recorded HOME, takeoff/landing coordinates, GPS fix/compass condition and RTL configuration **before changing flight parameters**.
- [ ] Identify whether repeated >5 s heartbeat gaps originate in the radio, USB/COM, power or application. Restore a truthful reconnecting/last-known state; link loss must not be interpreted as mission completion or failure.
- [ ] Reproduce the camera HTTP 409 timer conflict on the ground, determine whether a prior active timer/session or other state caused it, and verify an abort before arming on a failed camera setup.
- [ ] Ground-test capture across Wi-Fi loss/reconnection, a full import, file validation, partial-transfer retry and ACK while keeping camera power on.

### P1 — improve the next complete field record

- [ ] Estimate target arrival from route distance, planned speed, takeoff/climb and an adjustable lead; start timed images shortly **before** arrival. Measure prediction error against real flight and camera logs. This is an estimate, not a flight-controller trigger.
- [ ] Save and reapply resolution and JPEG quality; log actual dimensions, size, remaining capacity and failed capture attempts after every power-up.
- [ ] Replace the fixed count with a capacity-aware schedule that reserves PSRAM for camera/Wi-Fi, records when it stops, and offers capture intervals/duration appropriate to approach, target and return.
- [ ] After **verified** landing/disarm and camera Wi-Fi return, retry automatic sync, show transfer status, avoid duplicate imports, and ACK only after validated local storage. Offer manual recovery when landing state cannot be confirmed.
- [ ] Join event ID, mission ID, photo ID, actual/estimated capture time and provenance in a durable experiment record. Do not assign S1/weather coordinates to images without location evidence.

### P2 — research and later integration

- [ ] Measure orbit duration, flight energy and useful-image yield; test a shorter pattern only after the current mission and landing behaviour are understood.
- [ ] Evaluate smoke analysis on independently labelled images, with false alarms and missed smoke explicitly reported; the present stadium previews are not a wildfire test.
- [ ] Consider SD or another durable store if longer missions require more images. The board-side SD failure remains unresolved. A future flight-controller camera-trigger wire would need electrical and bench verification before use.
- [ ] Test multiple wildfire-relevant ground measurements and periodic survey logic as separate research phases.

For controlled future trials, record S1 event time, mission accepted, first airborne state, first entry into a defined target radius, each original image ID, return/land/disarm, sync start/completion, battery current/consumption, and pilot interventions. Repeat the same configuration enough times to report distributions rather than converting two sorties into a reliability percentage.

## Supplied preview gallery

### First ten chat previews

The numerical names below are chat attachment names, **not a verified chronology**:

![Initial chat preview 63748](./63748.webp)

![Initial chat preview 63749](./63749.webp)

![Initial chat preview 63750](./63750.webp)

![Initial chat preview 63751](./63751.webp)

![Initial chat preview 63752](./63752.webp)

![Initial chat preview 63753](./63753.webp)

![Initial chat preview 63754](./63754.webp)

![Initial chat preview 63755](./63755.webp)

![Initial chat preview 63756](./63756.webp)

![Initial chat preview 63757](./63757.webp)

### Twelve numbered camera previews

These filenames reflect camera IDs as supplied through chat. The WebP files are previews, not the original ESP32-CAM JPEG bytes:

![Numbered camera preview FG_0000](./named-photo-previews/FG_0000.webp)

![Numbered camera preview FG_0001](./named-photo-previews/FG_0001.webp)

![Numbered camera preview FG_0002](./named-photo-previews/FG_0002.webp)

![Numbered camera preview FG_0003](./named-photo-previews/FG_0003.webp)

![Numbered camera preview FG_0004](./named-photo-previews/FG_0004.webp)

![Numbered camera preview FG_0005](./named-photo-previews/FG_0005.webp)

![Numbered camera preview FG_0006](./named-photo-previews/FG_0006.webp)

![Numbered camera preview FG_0007](./named-photo-previews/FG_0007.webp)

![Numbered camera preview FG_0008](./named-photo-previews/FG_0008.webp)

![Numbered camera preview FG_0009](./named-photo-previews/FG_0009.webp)

![Numbered camera preview FG_0010](./named-photo-previews/FG_0010.webp)

![Numbered camera preview FG_0011](./named-photo-previews/FG_0011.webp)

## Related records

- [Issue #5: tracking and follow-up](https://github.com/Qysser/Forest-Monitor-Ground-Air/issues/5)
- [Desktop integration backlog #2](https://github.com/Qysser/Forest-Monitor-Ground-Air/issues/2)
- [Integrated desktop release notes](https://github.com/Qysser/Forest-Monitor-Ground-Air/blob/integration/forest-guard-desktop/desktop/distribution/README.md)
- [PSRAM contingency code](https://github.com/Qysser/Side-Projects/tree/main/ForestGuard-Camera-PSRAM)
