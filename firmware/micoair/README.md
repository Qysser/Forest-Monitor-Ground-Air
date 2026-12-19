# MicoAir ↔ ESP32-CAM photo bridge (candidate)

The verified 18 December bench captures established UART capture and SD storage.
This candidate adds an **onboard** trigger: the Lua script watches the 17-item
Forest Guard mission and captures once when each of its seven `LOITER_TIME`
items becomes current. Each hold settles for two seconds before capture. The
Lua script advances the mission after the image and completion JSON are saved;
the autopilot LOITER_TIME item has a 90-second ceiling, and the script requests
RTL after two failed attempts or 85 seconds without a completed image. If the
script itself stops, the autopilot can leave the hold at 90 seconds without an
image, so ground validation of this behaviour is required. Capture and transfer run on the flight controller with
no laptop timing dependency. Camera JPEG and completion JSON stay on MicoAir SD.

The desktop connects through the existing MAVLink telemetry port. After a
tracked RTL landing and disarm it lists `APM/scripts` via MAVFTP, downloads
completed image/JSON pairs, checks their size, JPEG markers, image decoder and
Adler-32, then archives and optionally performs visual-only local AI analysis.
It also offers manual **Download verified photos** and **View downloaded photos**
under Aircraft connection when the controller is disarmed. The FC never erases
an image on account of a laptop download.

## Installation for ground validation

1. Copy `fg_camera_sd.lua` into `APM/scripts/` on the **MicoAir** card, replacing
   the previous file. Keep the existing ESP32-CAM firmware if it already produced
   the verified 1600 × 1200 captures; `ESP32_CAM_FG1/ESP32_CAM_FG1.ino` here is a copy of that
   firmware, not a required new flash.
2. Keep the proven UART wiring and `SCR_ENABLE=1`, `SERIAL4_PROTOCOL=28`,
   `SERIAL4_BAUD=115`. Restart MicoAir and observe `FGCAM: ready` in messages.
3. Keep the propellers removed for software validation. Connect the desktop
   telemetry port, then use **Download verified photos** to retrieve the
   previous captures. Compare the local JPG and JSON against SD originals.

**Do not fly this candidate before validating the new mission trigger, mission
advance/timeout and photo transfer on the actual controller.** Lua APIs, SD free space and MAVFTP
through the specific radio link have not been verified on this hardware. A
`PreArm: Battery 1 low voltage failsafe` was present in the last bench log;
the flight application does not bypass that or any other arming check.

## Storage policy

Automatic captures use 2,300 rotating slots `FG_000001` through
`FG_002300`. At the accepted maximum 1.5 MB per JPEG this bounds camera data
below 3.45 GB on a nominal 4 GB SD, leaving roughly 0.55 GB for ArduPilot
logs, scripts and filesystem overhead. When all slots have been filled, the
next automatic capture removes the old pair in the next slot before reuse.
Previously downloaded laptop copies remain. This is a conservative capacity
bound, not an actual free-space measurement; a card already occupied by logs
may fill earlier. A failed transfer never creates a completion JSON.

The JSON position and GPS time are sampled when the ESP acknowledges the
image, not at the precise exposure instant. With no valid fix those fields
remain null. The desktop therefore does not assert geographic or weather
context from this metadata; it archives the image and may run visual AI.
