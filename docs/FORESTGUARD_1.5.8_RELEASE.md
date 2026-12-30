# ForestGuard 1.5.8 — Camera request recovery

Date: 2026-12-30

- Replace the permanent manual-capture blocker with **Recover and capture**. The existing unresolved request is reconciled on the next explicit ground capture; no automatic retry of the old photo.
- Require the exact known DYN2 arrival Lua plus fresh idle/ready reports, stable SCR_USER1 readback and a successful read-only SD inspection. Verify/import a complete previous pair, report incomplete or missing pairs without modifying originals, retire the former ID in the persistent high-water mark, and log the recovery before clearing the pending record. Only then request a new unique ID.
- Verify camera readiness before issuing the next manual capture, preserving the existing single-request, disarmed, heartbeat and dispatch checks. If readiness, SD access or state verification fails, stop and retain the unresolved record. Aircraft dispatch still requires no unresolved request.
- No changes to Lua, ESP32, UART speed, JPEG quality, AI model, or aircraft safety settings.
- Prior 1.5.7 physical USB trace (COM11 / 115200, 2026-12-30): 7,569 FTP sends, 7,568 parsed replies, a single CRC-invalid response recovered by retry, 1,780,402 file bytes read in 1,405.7 s; 22 JPG reads and 26 JSON reads. This was the ground-only traced execution, not flight validation. The separate camera readiness warning disappeared after the battery was connected.

37 desktop tests passed, including missing/partial/complete previous photo recovery, fresh readiness checks, changed-request refusal, and no retry after unconfirmed release. The new recovery sequence has not yet been verified on the physical controller or in SITL. Install through the existing desktop update channel; the launcher retains the prior program files. Ground test, propellers removed, vehicle disarmed: supply normal camera power, connect telemetry, wait for FGCAM readiness, select one photo, click Recover and capture and verify a fresh JPG+JSON. Do not fly until the required SITL and ground checks pass.
