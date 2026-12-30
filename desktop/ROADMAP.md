# Forest Guard Desktop — integration development roadmap

**30 December 2026 status:** Academic freeze at 1.5.11; [field evidence](../evidence/field-trial-2026-12-30/README.md). Six successful onboard automatic photos, seventh incomplete at hold ceiling; remaining roadmap items are not closed by this trial. Future exploratory work: precision landing with visual marker, wireless charging, onboard decision-making, embedded AI and sensor/image fusion. No flight release or operational readiness implied.

**Historical baseline:** Desktop V1 is an exploratory integrated application. V1.0.1 is a targeted map and desktop-launcher maintenance candidate. Physical-device validation and future integrated releases are tracked independently from the visual classifier research.

## Architecture and provenance

- [Visual AI research](https://github.com/Qysser/UAV-Forest-Smoke-Classification): training, datasets, model catalogue, evaluation evidence and E04 (three classifier heads, weights 5:3:1, threshold 0.35).
- [Ground–air engineering](https://github.com/Qysser/Forest-Monitor-Ground-Air): sensor communication, camera acquisition, flight experiment evidence and hardware development.
- This integration branch: desktop presentation, shared observations, geographic context, research experiment records, deployment tooling and release coordination. No replacement of either research history.

## V2 requirements and acceptance criteria

| ID | Component | Requirement / acceptance |
|---|---|---|
| FG-01 | Visual identity | Preserve the shield-and-palm mark, botanical green theme, two fixed-sidebar pages, independent scrolling, accessible motion and secondary dialogs. |
| FG-02 | Analysis modes | Select Visual Only, Geographic Analysis, or Integrated Monitoring for each observation source (local import, camera, sensor-associated images). Store the selected mode and provenance with the result. Unlocated imports must not inherit a sensor location or fetch its weather. Geographic mode needs an explicit location and capture date; distinguish current from historical weather. |
| FG-03 | Automation | Independent, persistent switches for automatic image classification, weather context, fire-history context, periodic acquisition and alerts. Manual analysis remains available. Keep model E04 scores distinct from contextual interpretation until independently validated. |
| FG-04 | Map | Real OpenStreetMap/Leaflet geographic view; accurate registered sensor markers and existing database zone centers; 500 m default diameter, adjustable; pan, zoom, fit, click-to-enter sensor coordinates, attribution, visible unavailable state when tiles fail. No fabricated live aircraft markers. |
| FG-05 | Phone | Dedicated phone registration and network sharing function, separate from aircraft camera. Diagnose address selection, LAN reachability, browser location permission and trusted HTTPS; retain manual map coordinates. |
| FG-06 | Camera | Separate connection controls and live-view panel for the aircraft camera, automatic preview upon a successful connection, explicit disconnected/stale state and local capture archive. Reconnection after link loss must be tested with physical camera. |
| FG-07 | Experiments | Real observations are the default workflow. Keep simulation as a small, explicit testing option under settings; never persist simulated observations as hardware evidence. Add experiment history and record intended acquisition parameters, actual timestamps, image counts, hold duration and outcomes. |
| FG-08 | Aircraft observations | Integrate read-only aircraft status and experiment record links; distinguish last-known telemetry from live data, record observed launch, return and landing outcomes when evidence is available. Existing flight-controller procedures remain separate from the environmental desktop release. Do not infer completion from link loss. |
| FG-09 | Time and energy | Use measured operation durations to estimate completion and show elapsed/estimated/remaining time. Store operator-entered measured energy and battery capacity; show unavailable rather than an invented battery estimate. |
| FG-10 | Environmental context | Weather zones use registered center and radius, refreshed at activation, relevant events and configurable intervals. Present rain, wind and context availability as advisory information; unknown weather and unknown battery are explicit states. Historical fire data is a separate planned source. |
| FG-11 | Installation | One desktop shortcut with approved Forest Guard ICO; use the local compatible Python environment, verify required imports, ask consent before installing missing dependencies, verify after installation and write diagnostic logs. |
| FG-12 | Updates | Check the versioned GitHub update-channel manifest on startup. Ask before download, fetch approved files from the exact distribution commit, verify per-file SHA-256 and size, restrict update files, create backup and preserve data, settings, model and environment. Test on Windows before activating the next production version. |
| FG-13 | Research traceability | Keep the AI model research repository and hardware repository independently maintained. Link changes and evidence, not undocumented performance claims. |

## Development sequence

1. Geographic map hotfix and Windows shortcut/bootstrap; verify on the user's actual Windows installation.
2. Source-specific analysis mode and context provenance; remove misleading default weather association for unlocated photos.
3. Phone registration reachability and camera live preview; physical wireless sensor and camera tests.
4. Experiment records and read-only telemetry integration; timing and energy evidence.
5. Historical fire data and validated environmental fusion; packaging, release tests and documentation.

## Current evidence

- Local V1 model inference and SQLite logging were tested in development.
- Map patch syntax and repeat-install behavior were tested on a copy of V1.
- Update archive handling was tested with synthetic releases, valid checksum, invalid checksum, forbidden data paths and preserved local records.
- Windows shortcut creation, external map loading, real wireless sensor behavior and end-to-end release delivery require device/Windows verification.

## Research coordination — 2026-12-26

See the [shared research roadmap](https://github.com/Qysser/UAV-Forest-Smoke-Classification/blob/main/research/fieldwork-roadmap.md#research-roadmap--2026-12-26-planned-not-implemented) for planned Late Fusion / Decision Fusion, Google Coral feasibility and the proposed multimodal fire-monitoring paper. The production channel remains 1.5.0 at the reviewed manifest; the [image-context 1.5.1 candidate](https://github.com/Qysser/Forest-Monitor-Ground-Air/tree/feature/image-context-v1.5.1) is the existing experimental starting point for FG-02/FG-03/FG-10, not a released or validated fusion system. Prioritize capture provenance, local FIRMS archive inventory and independently labelled evaluation before new decision logic. Keep the visual inference and ground-station flight/battery control separate; no contextual veto of visual smoke alerts, no automatic dispatch decision from unvalidated fusion. No release or code change accompanies this roadmap update.
