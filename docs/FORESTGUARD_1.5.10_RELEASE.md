# ForestGuard 1.5.10 — experimental camera arrival tolerance and diagnostic trace

Date: 2026-12-30. Test candidate; physical flight and SITL validation pending.

Field result reported by operator: the S1 mission flew, reached the sensor and returned, but SD contains images only through FG_100038; the flight began with planned ID 100039. GCS heartbeat was lost during the flight. No contemporary DataFlash log is available. Root cause of zero images is not yet established.

Camera-only changes:
- Horizontal GPS accuracy limit 3 -> 5 m, arrival distance 2 -> 5 m, relative height error 1.5 -> 3 m, horizontal motion 0.8 -> 2 m/s, vertical motion 0.5 -> 1 m/s, continuous stable interval 1000 -> 600 ms.
- Keep AUTO, verified nonzero LOITER_TIME hold, fresh 3D GPS (<=2000 ms) and valid AHRS position/velocity. Recheck arrival before exposure. No change to navigation, takeoff, RTL, independent hold ceiling, failsafes, prearm protections, flight limits, UART protocol or image integrity verification.
- Add short GCS messages and best-effort per-plan SD trace APM/scripts/FGD_<8-digit-token>.txt. Trace includes plan acceptance, AUTO active, hold/index, first failed arrival predicate, exposure blocks, capture/save, revocation and stop. Waiting log is throttled to every 5 s; SD writes capped at 120 lines per plan; failure disables SD diagnostics without preventing capture. Trace is not a full flight record or replacement for DataFlash.
- Accept both known previous and new Lua fingerprints in the desktop verifier (including CRLF normalization); unknown file still refused. Lua must be copied separately with exact name fg_camera_sd.lua. ESP32 firmware stays unchanged. Old camera firmware remains compatible.
- No change to automatic log retrieval; on ground inspect LOG_BACKEND_TYPE, LOG_BITMASK, SD directory and storage status to determine why no new DataFlash log was created. Do not erase existing logs.

Validation: 44 desktop tests and 9 Lua VM mock/compiler tests; actual ArduPilot SITL and hardware not tested. Remove propellers, keep vehicle disarmed, verify a single ground photo and its JPG+JSON, then perform SITL checks before any further physical flight. Resolve EKF/compass and telemetry errors first. Backup old Lua and desktop data; launcher preserves old application file versions.
