# ForestGuard 1.5.9 — Recover a stale MAVFTP read session

Date: 2026-12-30

Observed on physical ArduCopter 4.6.2: FGCAM reports ready, SD directory listing works, but OpenFileRO fails with NAK code 1 for both fg_camera_sd.lua and FG_000001.json. This is separate from the prior capture recovery marker. In the exact upstream Copter-4.6.2 GCS_FTP.cpp OpenFileRO handler, generic Fail is returned if the previous file descriptor remains open; filesystem stat/open failures instead return FailErrno. List/read reply activity can keep the current session active. See https://github.com/ArduPilot/ardupilot/blob/Copter-4.6.2/libraries/GCS_MAVLink/GCS_FTP.cpp#L247-L285 .

- On OpenFileRO NAK 1, send ResetSessions for the matching session 0, require ACK, and attempt one fresh open. Stop if the retry or reset fails.
- Check TerminateSession ACK. If termination fails while disarmed/connected, reset the matching read session; no cleanup commands when permission has expired. Log successful recovery as micoair_ftp_recovery.
- No reset on unrelated open errors; no remote file writes/deletes and no change to camera request state, configuration, UART/ESP32/Lua, AI or flight protections.
- Retains 1.5.8 camera request recovery and persistent unique photo IDs.

43 desktop tests passed, including six added regression tests exercising the stale open file, reset failure, bounded retry, termination failure, unrelated errors and disarmed permission. The specific new recovery has not been tested on hardware or SITL; do not treat installation as flight approval. Close other GCS connections and test one verified download and one ground capture with normal camera power, propellers removed and aircraft disarmed. The existing update channel backs up the earlier program files.
