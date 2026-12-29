# ForestGuard 1.5.7 — MAVFTP compatibility and diagnostics
Date: 2026-12-29

Hardware observations: ArduCopter 4.6.2 on MicoAir H743 V2 loads the 1.5.6 Lua bridge and emits the DYN2 readiness message every five seconds. Mission Planner lists the SD directory successfully over USB. ForestGuard receives live telemetry over the same USB settings but reports no response to ListDirectory (opcode 3).

Changes:
- Use the absolute physical SD directory `/APM/scripts`, matching the tested Mission Planner directory. SITL directory remains unchanged.
- Allow four bounded listing requests with a four-second reply deadline. File-read deadlines are unchanged.
- Report actual FTP sends by the serial owner, received and rejected packets, foreign-source replies, path, offset and sequence on timeout. A queued command is not counted as sent until the serial owner writes it. Foreign replies are still rejected.
- Recheck the existing disarmed/connected permission immediately before each wire send. The Lua digest check and all flight safety checks remain intact.

31 desktop unit/integration tests passed, including three new FTP regression scenarios. Computer-side tests use mock replies; root cause of the real timeout has not been demonstrated, and the USB test must be repeated. Real SITL and propeller-free flight-system verification remain pending. No new Lua/ESP32 firmware or flight configuration changes are required.

Update through the normal desktop channel, connect the disarmed controller, and first use Download verified photos. If it times out, provide the complete new error detail. Do not attempt flight while the verification fails.
