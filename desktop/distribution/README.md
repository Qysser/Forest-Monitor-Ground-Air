# Forest Guard desktop 1.2.0 — device connection test release

- Persistent sensor IPv4 label, comparison with authenticated source IP, and integrated Wi-Fi listener start/stop.
- Camera IPv4/HTTP address can be saved before connecting.
- Aircraft serial receive-only telemetry with COM-port enumeration, heartbeat freshness, GPS fix, satellite count and reported battery values; optional consent-based pymavlink installation.
- Existing visual identity, model, weather, local records and observation modes preserved.

Validation: Python compilation and JavaScript syntax checks passed. Local tests verified address validation and persistence, an authenticated HTTP sensor message on loopback, and telemetry processing with mocked serial/parser objects. Physical ESP32, camera, flight controller, pymavlink parser compatibility and Windows runtime still require device verification. No outbound aircraft commands are transmitted. No flight-control logic is modified.
