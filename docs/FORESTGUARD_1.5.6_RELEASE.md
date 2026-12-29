# ForestGuard 1.5.6 — Lua compiler compatibility fix
Date: 2026-12-29

The MicoAir H743 V2 / ArduCopter 4.6.2 boot log reported `fg_camera_sd.lua:413: too many local variables (limit is 100) in main function`. The original top-level Lua function had 102 local declarations in the Lua 5.3 compiler listing. Seventeen private helper functions are now fields in a single local table (86 locals in the new listing). The capture protocol, image verification, arrival checks, flight safety gates, camera resolution, UART baud and ESP32 firmware are unchanged.

The desktop's exact normalized SHA-256 allowlist is updated to accept the corrected script only. Versions 1.5.5 and earlier are preserved in Git history and the previous release manifest; do not restore the incompatible script to this controller as a remedy.

## Validation
- Lua 5.3 compiler syntax and main-function local count regression: passed.
- Six Lua mock scenarios: passed (success, release loss, checksum loss, pilot override, boot token, hold departure).
- 28 desktop regression tests: passed.
- Actual ArduPilot SITL and propeller-free hardware validation: pending; no flight approval.

## Deployment
Update the desktop via the existing update channel. Back up the existing Lua file outside the active scripts folder, replace only `/APM/scripts/fg_camera_sd.lua` with the corrected repository file, and reboot the disarmed controller without propellers. Verify the FGCAM readiness message and absence of the compiler error; complete ground capture and SITL checks before considering flight. Keep existing hardware camera firmware and flight safety settings unchanged.
