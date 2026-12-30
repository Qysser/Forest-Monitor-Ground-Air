# ForestGuard 1.5.11 — canonical integer camera command IDs

Date: 2026-12-30. Camera test candidate; no physical flight validation.

Field diagnostic FGD_04280982.txt records HOLD 3 at 181995 ms, CAPTURE 100058.0 at 182621 ms and STOP camera failure at 182726 ms. This confirms hold/arrival detection and camera start, followed by a failure during the camera transaction, not a missing arrival. The original exact ESP error was not retained in 1.5.10's SD trace.

Root cause reproduced: a mission's SCR_USER6 base is a Lua floating-point value (100058.0), and Lua concatenation in the previous FG1 CAP command can serialize it with the decimal suffix. The installed DYN2 ESP parser requires sscanf("FG1 CAP %lu %c") == 1: the integer consumes digits and the extra conversion consumes the decimal point, rejecting the entire command. Compiled C check confirmed that 100058.0 is rejected and 100058 accepted. Regression harness with floating-point parameters and the ESP's strict integer CAP grammar fails on 1.5.10 and succeeds after the fix. This is a demonstrated, strongly supported cause; the exact original camera reply is still not recorded.

Fix:
- Validate and normalize photo ID to an integer both when accepting the mission base and at capture entry.
- Serialize CAP and DONE (including retry) explicitly as decimal integer strings; match NOFRAME with the same canonical ID. CFG/GET already used integer formatting. Preserve all camera and mission protection checks and protocol integrity.
- Write exact automatic-capture failure reason and transaction phase to bounded FGD trace, before clearing the plan. Canonical capture ID and new TEST1511 marker in trace.
- Recognize exact new Lua digest in desktop (preserve known previous digests, reject unknown). Update Lua file separately on SD.
- No changes to ESP32 firmware, camera tolerance, UART setting, autonomous navigation, failsafes, arming, hold ceiling or return; no changes to historical images/settings/database.

Tests: 44 desktop tests and 11 Lua VM/compiler tests (float ID regression, strict parser, valid/malformed command/error trace, lost release acknowledgement, previous protections); compiled C parser check above. ArduPilot SITL and hardware are not yet validated. Bench with props removed and disarmed; test SITL before real flight. Resolve telemetry/compass/battery warnings and DataFlash logging before further physical flight. Retain backup of previous Lua; launcher preserves old app files.

## Field evidence update — 30 December 2026

The operator supplied the exact installed 1.5.11 Lua and an onboard trace documenting six successful arrival-triggered captures and an incomplete seventh. The original release validation statement above records the pre-flight-test state. [Field report, diagnostics and limitations](../evidence/field-trial-2026-12-30/README.md). Freeze this version for the academic report, not operational approval; further flight checks and independent AI field evaluation remain pending.
