# Forest Guard desktop 1.1.0 — integration test release

- Source-specific modes and automatic-analysis preferences; imported images without provenance default to visual-only inference. Located observations record coordinates, capture time, context status and archive provenance.
- Current weather only for recent located observations. Historical weather and fire-history acquisition are explicitly marked as not connected. E04 scores remain visual-only.
- Separate camera dialog with real JPEG frame refresh, capture and archive; phone registration dialog exposes laptop IPv4 choices and manual coordinate registration.
- Persistent experimental records, operator-observed outcomes, linked images, optional recorded measurements and duration estimates from completed records of the same type.
- Simulation tools hidden by default. Existing visual identity, geographic map, weather zones, wireless listener and SQLite records preserved.

## Validation

Python and JavaScript syntax, actual packaged E04 inference on a generated test image, source-mode and context isolation, database migration, experiment records and duration estimates passed locally. An offline browser test with a mock local API verified navigation, settings, operation dialog, camera and phone dialogs, and simulation preference.

The new experimental record is not a flight controller and does not issue aircraft commands. The camera preview uses successive JPEG frames, not a full-rate MJPEG video stream. Automatic phone GPS still requires a trusted HTTPS origin. Sensor-associated image preferences are stored; the current PIR receiver delivers motion events, not images. External map tiles, physical camera and sensor communication, Windows runtime and remote update delivery require real-device testing. The original model checkpoint is not altered.
