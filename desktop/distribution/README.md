# Forest Guard desktop 1.4.1 — opening animation and bounded observation list

The opening animation uses the existing Forest Guard mark, lasts about two seconds, and can be replayed from Settings. It does not delay network or device initialization and is skipped when reduced motion is requested.

The Observation archive panel shows the latest 10 visual records. Open archive retrieves older records from the existing SQLite database in groups of 10; it does not delete historical observations. The live state response now sends 10 visual records instead of 30.

## Earlier visual decision policy

The original E04 checkpoint, training evidence and weighted decision (5:3:1, threshold 0.35) are preserved. The new default is an exploratory D + Joint consensus policy: M02 is excluded from inference, each remaining classifier votes at 0.50, agreement yields smoke or no_smoke, disagreement yields uncertain. The displayed equal-weight mean is descriptive, not the decision rule. The original E04 policy remains selectable. Policy is saved locally and recorded for each result.

Retrospective analysis of the existing 5,808 pooled labelled entries, using saved individual hard predictions: 2,850 true smoke, 149 false smoke, 1,913 true no-smoke, 879 missed smoke, and 17 uncertain (15 smoke, 2 no-smoke). Relative to original E04 (335 false positives, 395 false negatives), this policy trades sensitivity for fewer false alarms. The pooled entries include duplicates across collections and are not an independent validation set. D and Joint share a feature extractor. This is a new decision policy, not retraining or evidence of improved generalisation.

Verified locally: Python and JavaScript syntax; agreement, disagreement and threshold cases; actual checkpoint inference and unchanged E04 outputs on one generated image; policy setting validation and database provenance. Physical Windows interface and field performance require validation.

Camera review: supplied HTTP server supports JPEG capture and streaming, but the supplied main sketch is a PIR serial sketch. No SD capture/synchronisation mechanism is established by these files. Camera firmware is not changed.
