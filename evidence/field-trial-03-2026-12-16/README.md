# ForestGuard field trial 03 — 16 December 2026

This is the operator's provisional label for the third field trial. The operator reports two autonomous sorties at a stadium: departure, travel to the selected observation area, a hold/orbit, return and landing. The attached images show frames received from the ESP32-CAM after the trial. Their individual capture times and GPS coordinates were not recorded by the camera, so the images are not assigned to a specific waypoint or sortie. Flight-log and camera-log measurements are still pending.

## Observations and follow-up
- The camera timer starts before/around departure, so images should begin shortly before reaching the target. Investigate an estimated delay based on route distance, planned speed, takeoff/climb time, and an adjustable early margin; validate against flight timestamps. The camera has no direct flight-controller trigger.
- Only roughly ten photos were observed. Determine whether the 120 s duration, 10 s interval, stored-image size, PSRAM budget, missed frames or timer state caused this. Offer a safe capacity-aware capture limit with memory reserved for camera and Wi-Fi.
- Photos are small and blurry. Current firmware forces QVGA during camera setup on each power-up. Persist selected resolution/quality and check exposure, motion blur, camera orientation and available PSRAM before increasing quality.
- The desktop disconnects aircraft telemetry after five seconds without a MAVLink heartbeat. Diagnose actual link gaps and provide clear disconnected/reconnecting state without treating loss of ground link as proof of mission outcome.
- The landing point was offset from takeoff on both sorties, per operator. Inspect HOME/RTL settings, GPS and compass quality, and actual log coordinates before changing landing behavior.
- Postflight photos were available only after manual sync. Investigate automatic retry after verified landing and Wi-Fi return, while camera remains powered, without duplicate imports or silent loss.
- The observation orbit/turn worked but lasted longer than desired. Optimise later after timing and energy measurements.

## Camera frames supplied by the operator

These are ten chat-provided preview images, converted to WebP by the chat attachment pipeline, not the original ESP32 JPEG files. They show a stadium, running track and ground. Do not infer frame chronology from the numerical filenames.

![Camera preview 63748.webp](./63748.webp)

![Camera preview 63749.webp](./63749.webp)

![Camera preview 63750.webp](./63750.webp)

![Camera preview 63751.webp](./63751.webp)

![Camera preview 63752.webp](./63752.webp)

![Camera preview 63753.webp](./63753.webp)

![Camera preview 63754.webp](./63754.webp)

![Camera preview 63755.webp](./63755.webp)

![Camera preview 63756.webp](./63756.webp)

![Camera preview 63757.webp](./63757.webp)


## Additional numbered camera exports (12 images)

The operator subsequently attached twelve images labelled FG_0000 through FG_0011. These uploads are WebP chat previews (320 × 240 pixels), **not the original JPEG bytes** and do not contain verified image timestamps or GPS coordinates. Preserve this distinction when assessing image quality or timing. Their naming order reflects camera file IDs, not independently verified flight phase.

![Numbered camera preview FG_0000.webp](./named-photo-previews/FG_0000.webp)

![Numbered camera preview FG_0001.webp](./named-photo-previews/FG_0001.webp)

![Numbered camera preview FG_0002.webp](./named-photo-previews/FG_0002.webp)

![Numbered camera preview FG_0003.webp](./named-photo-previews/FG_0003.webp)

![Numbered camera preview FG_0004.webp](./named-photo-previews/FG_0004.webp)

![Numbered camera preview FG_0005.webp](./named-photo-previews/FG_0005.webp)

![Numbered camera preview FG_0006.webp](./named-photo-previews/FG_0006.webp)

![Numbered camera preview FG_0007.webp](./named-photo-previews/FG_0007.webp)

![Numbered camera preview FG_0008.webp](./named-photo-previews/FG_0008.webp)

![Numbered camera preview FG_0009.webp](./named-photo-previews/FG_0009.webp)

![Numbered camera preview FG_0010.webp](./named-photo-previews/FG_0010.webp)

![Numbered camera preview FG_0011.webp](./named-photo-previews/FG_0011.webp)
