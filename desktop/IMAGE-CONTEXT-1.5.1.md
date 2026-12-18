# Image evidence and environmental context — 1.5.1 candidate

Based on the production 1.5.0 desktop, with no flight-controller, arming, mission, serial or safety changes. This is a review candidate, not an activated update.

- Existing Visual Only, Geographic Analysis and Integrated Monitoring modes remain. For newly imported images in the latter two modes, read a hash-matched local sidecar or EXIF with explicit timezone and GPS. If unavailable, analyse visually and show missing metadata. Manual override is opt-in. Registered sensor location is not substituted for camera location when metadata exists.
- Sidecars: data/photo_metadata/<SHA-256 of original image>.json, schema_version 1, image_sha256, capture_utc (timezone-aware), latitude, longitude, optional flight_id, image_id, altitude_m, altitude_reference, clock_source. These are declared metadata, not authenticated hardware evidence. No automatic flight ID inference. A future acquisition adapter creates these files. Existing PSRAM imports cannot acquire historical metadata that was never recorded.
- Source image bytes retained under data/original_images/<sha256>.image; derived JPEG remains for model inference. New additive photo_provenance table stores metadata and local weather context. No old rows are rewritten.
- Local weather lookup uses a provisional 30-minute and 1-km limit and returns source, time offset, and distance, explicitly regional not airborne. No current-weather substitution for historical imports. Missing cache is displayed. Historical online backfill, offline regional data cache expansion, true onboard capture metadata generation and automatic fire data downloading remain outstanding.
- An inline result beside the selected image shows the actual classification/model score and metadata/weather/fire statuses. No alteration to the classifier thresholds.
- Test on Windows and with real image files before promotion. No firmware or new installation.

## Local fire archive
Optional locally supplied FIRMS CSV at data/fire_history/firms.csv, with latitude, longitude, acq_date and acq_time columns. Integrated mode with fire history enabled and requested counts detections in a provisional 30-day / 10-km window before capture. The report records archive hash, actual date range, malformed records and scope; does not claim coverage or individual confirmed fires. Missing/invalid cache is explicit. No network request per photo, no fire probability, no automatic downloading. Historical weather backfill from a documented source remains a separate task.

Focused synthetic test source: desktop/distribution/test_image_context.py. No aircraft connection required. Run before Windows promotion.
