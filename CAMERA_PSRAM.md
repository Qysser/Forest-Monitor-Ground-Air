# ESP32-CAM / PSRAM — active work register

Updated 2026-12-17. [Historical register](https://github.com/Qysser/Forest-Monitor-Ground-Air/blob/97be96060f7210aa0bd3d30de50fc967c3edc2c8/CAMERA_PSRAM.md). Two ESP boards reported; second model not confirmed.

## Current
- [ ] CAM-01 Preserve original JPEGs; verify hashes, dimensions, sizes and failures. Persist frame size/JPEG quality, interval and configuration across power cycles; only explicit edits change them.  
  _Added: 2026-12-17 · Completed: —_
- [ ] CAM-02 Capacity-based capture: measure PSRAM use and reserve headroom for capture/Wi-Fi; stop based on byte budget, not arbitrary picture count; expose remaining capacity and failures. Evaluate image quality, vibration and lighting.  
  _Added: 2026-12-17 · Completed: —_
- [ ] CAM-03 Investigate HTTP 409: documented pre-arm refusal, underlying active state unconfirmed. Verify timer lifecycle and duplicate prevention on bench.  
  _Added: 2026-12-17 · Completed: —_
- [ ] CAM-04 Evaluate flight-controller-linked camera metadata and event timing, synchronized timestamps and GPS provenance; retain standalone timer as reference until physical interface/firmware and timing tested.  
  _Added: 2026-12-17 · Completed: —_
- [ ] CAM-05 Evaluate second ESP32 for auxiliary storage/environmental processing. Confirm chip, PSRAM, interfaces and power; external SPI microSD is candidate, USB-C alone does not establish host support. Camera SDMMC/SPI failure remains unresolved.  
  _Added: 2026-12-17 · Completed: —_
## Later — software
- [ ] CAM-S01 Automatic photo import after verified landing; retry/deduplicate, verify file before acknowledgment, preserve manual recovery. Manual import demonstrated; automatic completion unverified.  
  _Added: 2026-12-17 · Completed: —_
- [ ] CAM-S02 Investigate lightweight visual marker detection on suitable camera processor as separate stationary bench feasibility test; full smoke CNN inference on current ESP32 not assumed feasible.  
  _Added: 2026-12-17 · Completed: —_
## Observations
- [x] PSRAM contingency and manual JPEG import demonstrated (operator observation, 2026-12-16); database has 12 registered digests, original bytes still needed.
- SD failure, QVGA power-on reset and volatile PSRAM remain limitations. The reported 2,282,728-byte image budget is a bench observation, not universal capacity guarantee.
