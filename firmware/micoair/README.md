# ForestGuard UART performance — ground-only candidate

Base: PR #8, commit 13f44d3a6761df1d8e619d60923d0f6d01295b9a.
No desktop, autopilot safety settings, photo resolution or existing production
release changes. The candidate is ground-only (BENCH_ONLY=true). Keep the
original firmware/script as rollback. No physical UART speed has been validated.

## Profiles (match both ends)

Edit FG_PROFILE in ESP32_CAM_FG1.ino (or compiler define) and PROFILE at the
start of fg_camera_sd.lua. Keep BENCH_ONLY=true. Use the same profile.
Both default to 0; the Lua script explicitly sets port:begin(BAUD).
Keep the existing SERIAL4_PROTOCOL=28, wiring, and other settings. The
protocol INFO handshake checks speed, chunk, profile and camera-ready
before any capture. Do not change the telemetry baud to match this UART.

| Profile | Baud | Chunk | poll | SD readback block |
|---|---:|---:|---:|---:|
| 0 | 115200 | 192 | 20 ms | 256 |
| 1 | 230400 | 192 | 20 ms | 256 |
| 2 | 460800 | 192 | 20 ms | 256 |
| 3 | 921600 | 192 | 20 ms | 256 |
| 4 | 921600 | 384 | 5 ms | 512 |

Profiles 1–3 isolate baud from scheduling/chunk changes. Profile 4 is an
experimental throughput candidate, only test after profile 3 passes.
A UART receive buffer smaller than a full response or an instruction limit
could cause profile 4 to fail; no silent automatic promotion.

## Propeller-free physical test

1. Remove propellers, keep FC disarmed, resolve battery fault normally.
   Back up the current Lua and ESP sketch and leave application unchanged.
   Use the known AI-Thinker pin mapping and the same Arduino ESP32 board/core
   configuration that worked previously. The supplied board_config.h is for
   AI-Thinker ESP32-CAM only; confirm actual board type before flashing.
2. Upload the matching ESP sketch and copy matching Lua as
   APM/scripts/fg_camera_sd.lua. Do not keep two active camera scripts.
   Restart both. Wait for "UART profile ... verified handshake".
3. In Mission Planner set SCR_USER1 to 0 then an unused positive ID
   (e.g. 100001); use a different unused ID for each successful capture.
   Wait for SAVED and TIMING. Verify JPG opens and size/Adler32 match JSON.
   TIMING separates CAP→READY, write, and SD verify+release in milliseconds;
   desktop MAVFTP time is excluded. JSON includes baud, chunk, ack, write,
   verify durations. Uptime/GPS provenance unchanged.
4. Start with three captures per profile for screening. Proceed to the next
   profile only if all three are correct and no time-limit, checksum, timeout,
   UART or battery-related issues occur. For profile 4 or the fastest
   candidate, repeat at least 20 diverse images and record size, times,
   failures and percentile latency; inspect FC logs and SD free space.
   Any failure means stop promotion; return to the last stable profile.
   3–5 s is a target for ~152 KB images, never a guaranteed result.
5. On failed capture, never treat a partial JPG as complete. Retry the same
   unsaved ID via 0 then ID, or restart both devices (not in flight) if the
   ESP retains a stale frame. Never overwrite verified JPG+JSON pairs.
6. Roll back by restoring both prior files and restarting both. Do not fly
   with the bench candidate. No autonomous advance or airborne photo queue
   is enabled; those depend on physical throughput and safety validation.

The existing code retains the ESP camera frame in PSRAM until verified
JPG+JSON are saved and DONE is acknowledged. No full-image duplicate in Lua
or additional PSRAM frame queue; bounded chunks and SD readback preserved.
Full-image Adler32, per-chunk checksum, JPEG markers, and 1600x1200
validation remain. Host tests use synthetic JPEG-marker-framed bytes,
not a real camera image, with simulated serial/SD and C++ API stubs.
No Arduino target toolchain or hardware is available in this environment.

## Host regression

Run `python3 tests/test_uart.py` from this folder (requires liblua5.4 or
libtexlua53). It checks all five profiles, timing fields, exact file bytes,
handshake mismatch, rejected resolution, corruption, full hash, SD readback
corruption, dropped data, and armed interlock before/during transfer.
For ESP source-level tests:

```sh
for i in 0 1 2 3 4; do
  g++ -std=c++17 -Wall -Wextra -Werror -DFG_PROFILE=$i -Itests/stubs tests/test_esp.cpp -o /tmp/fg_test_esp && /tmp/fg_test_esp || exit 1
done
```

These tests verify logic only. They are not Arduino firmware compilation,
UART timing, ArduPilot scheduler budget, or hardware validation.
