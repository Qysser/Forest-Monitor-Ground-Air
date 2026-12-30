# Development archive and rollback — 30 December 2026

**Academic freeze:** current research reference is 1.5.11, with the partial field result documented separately in [the evidence report](../../evidence/field-trial-2026-12-30/README.md). This is not a flight safety certification.

- [Baseline branch](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/archive/forestguard-1.5.11-field-baseline-2026-12-30) pins the update channel as deployed before evidence-only edits.
- [Immutable 1.5.11 payload](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/f7a81e2321e7b6fb8ae52a48f25a63c25553ae04), [channel commit](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/dd86025f0144d8b192e2f7e7c894e8d56d68b134); installed Lua digest in the field evidence report.
- Historical software and experimental branches are indexed below, not deleted or rewritten. Main retains the earlier trial implementation. Do not mix firmware versions or treat historical experiments as current.
- Historical release manifests: [desktop/releases](../../desktop/releases); incremental release notes remain in [docs](..). For rollback use the existing launcher backup / matching pinned payload and matching SD Lua, only after disarmed ground checks. No update channel changes, version bump or auto-downgrade was made for this documentation milestone.
- Authoritative private task registers remain in Personal-Workspace. AI model history and the archived failed experiment remain in the separate AI research repository.

| Preserved branch | Immutable reference | Role |
|---|---|---|
| evidence/field-trial-03-2026-12-16 | [161dc14](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/161dc147c054d7ddedacbfa4db8b6c7832d0dade) | Historical reference; no current distribution implied |
| feature/camera-timer-sd | [114d5ea](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/114d5eae90351f4538febf45ac1c88024db3022a) | Historical reference; no current distribution implied |
| feature/fg-dyn2-ground-candidate-20261227 | [315fa9c](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/315fa9c5d2da65a2aa5eda92c59f36b2bdb59862) | Historical reference; no current distribution implied |
| feature/image-context-v1.5.1 | [4832e72](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/4832e72914b8321224524de1e72f431c8c6ac810) | Historical reference; no current distribution implied |
| feature/launch-motion-recent-archive | [cbeeb5f](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/cbeeb5f3003129282f9de897111e26dd95dc228a) | Historical reference; no current distribution implied |
| feature/micoair-arrival-mavftp-candidate-20261218 | [90dfbfc](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/90dfbfcfe903483dc3ae6eaa33081b38877b33ee) | Historical reference; no current distribution implied |
| feature/micoair-onboard-photo-sync-20261219 | [13f44d3](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/13f44d3a6761df1d8e619d60923d0f6d01295b9a) | Historical reference; no current distribution implied |
| feature/micoair-uart-bench-20261220 | [7a05b92](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/7a05b92fb3380a9717246dcb7db92789f2418ec2) | Historical reference; no current distribution implied |
| feature/mobile-sensors-smoke-review | [5d3dbd0](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/5d3dbd09b5fbdfb280fc308c3955ff683f67d54b) | Historical reference; no current distribution implied |
| feature/postflight-evidence | [c0073df](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/c0073df1732fc3e8c4c2e903d74da286e27c77c6) | Historical reference; no current distribution implied |
| internal/master-checklists | [619da4c](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/619da4c289adc77df988e7bbbe1260f8911c973d) | Historical reference; no current distribution implied |
| main | [f274af8](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/f274af875c185e57aa03d744839b6771a78cbcfa) | Earlier field-trial implementation (retained) |
