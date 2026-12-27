# ForestGuard UART DYN2 — ground-only candidate

Replace both the ESP32 sketch (keep board_config.h next to it) and the
MicoAir Lua script. Retain the prior DYN1 pair for rollback. Restart both
once; the protocol version DYN2 deliberately rejects DYN1.

## Mission Planner parameters
- SCR_USER1: unique positive capture ID (1..999999); 0 re-arms a failed ID.
- SCR_USER2: 0 (default 192), 192, 256, 384, 512 bytes.
- SCR_USER3: 0 UXGA 1600x1200 (default), 1 SXGA 1280x1024,
  2 HD 1280x720, 3 XGA 1024x768, 4 SVGA 800x600,
  5 VGA 640x480, 6 QVGA 320x240.

Set SCR_USER2 and SCR_USER3 and write them before changing SCR_USER1.
Never change an active transfer's configuration; changes are latched at
the next new request. An invalid setting is refused. Reset SCR_USER1 to
0, correct the setting and send a fresh/unsaved ID. An ESP retained frame
after a failed capture can only be retried with the original settings
and ID; if unrecoverable, restart both devices on the ground.

Keep UART at 230400 baud, RX limit 128 bytes, Lua period 20 ms, SD readback
block 256, JPEG quality 10, original wiring and all safety settings.
ESP allocates the maximum resolution camera buffers at initialization.
A resolution switch uses the camera driver's set_framesize API, discards
a transitional matching frame and rejects stale encoded JPEG dimensions.
This does not require reflashing or rebooting between normal captures.
The first capture at a new resolution can be slower. JSON records the
negotiated resolution_id, actual width/height, config_ack_ms and the
existing capture, write and verification timing/checksum fields.

## Ground test
Remove props, keep the FC disarmed, resolve the battery fault normally
before flight, do not bypass safety checks. BENCH_ONLY remains true.
Wait for "verified handshake DYN2 230400". Start with SCR_USER2=512,
SCR_USER3=3 and a fresh unused ID (e.g. 100016). Wait for SAVED and TIMING.
Verify JSON and original JPG. Test each size in unchanged lighting/camera
position, then compare actual compressed bytes and throughput. Capture
at 1600x1200 again to test switching back. No in-flight approval.

## Host regression (from the parent directory)
g++ -std=c++17 -Wall -Wextra -Werror -fPIC -shared -Itests/stubs tests/bridge.cpp -o tests/libbridge.so
python3 tests/host_test.py

Uses a mocked camera (synthetic JPEG SOF and marker-framed bytes, not a
real decodable image), serial and SD, with desktop Lua 5.4. Tests 40
captures across all requested resolution/chunk combinations, stale
frames, failed configuration, arm interlock and checksum errors. Not an
Arduino target compile, hardware or flight/scheduler validation.
