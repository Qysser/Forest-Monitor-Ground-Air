# Experiment 06 — Repeated Camera Performance Evaluation, 1 January 2027

## Purpose
Evaluate reproducible embedded camera communication and storage performance at two resolutions suitable for comparison with published serial-camera systems.

## Experimental setup

The aircraft remained disarmed during this ground test. Ten operator-triggered captures were requested through Mission Planner, five at 320 × 240 followed by five at 640 × 480. The ESP32-CAM (OV2640) transferred JPEG files over UART to the MicoAir H743 V2 flight controller's SD storage. UART baud rate was fixed at 230400, packet size at 512 bytes, and JPEG quality setting at 10 for all ten captures.

## Results

| Metric | 320 × 240 (n = 5) | 640 × 480 (n = 5) |
|---|---:|---:|
| Verified JPEG–JSON pairs | 5 / 5 | 5 / 5 |
| JPEG size (kB) | 9.008 ± 0.819 | 23.667 ± 1.082 |
| Transfer and SD write (s) | 1.867 ± 0.163 | 4.849 ± 0.241 |
| SD reread verification (s) | 0.722 ± 0.076 | 1.923 ± 0.083 |
| Sum of recorded stages (s) | 2.643 ± 0.188 | 6.831 ± 0.265 |
| Effective write rate (kB/s) | 4.825 ± 0.062 | 4.882 ± 0.035 |

Values are means ± sample standard deviations. Decimal kB = 1000 bytes. The effective write rate is the mean of individual JPEG-byte / write-millisecond ratios. The sum of recorded stages includes configuration acknowledgement, capture acknowledgement, transfer/write and SD reread verification; laptop retrieval and full workflow latency are excluded.

All ten original JPEG files were decoded locally and verified against their recorded byte count, dimensions and Adler-32 checksum. GNSS was invalid during the ground test, so the metadata records no geographic association.

## Experimental records

- [Individual measurements (CSV)](measurements.csv)
- Original JSON metadata: [FG_200001](metadata/FG_200001.json) · [FG_200002](metadata/FG_200002.json) · [FG_200003](metadata/FG_200003.json) · [FG_200004](metadata/FG_200004.json) · [FG_200005](metadata/FG_200005.json) · [FG_200006](metadata/FG_200006.json) · [FG_200007](metadata/FG_200007.json) · [FG_200008](metadata/FG_200008.json) · [FG_200009](metadata/FG_200009.json) · [FG_200010](metadata/FG_200010.json)

The original images are retained in the research evidence archive and are not included in this public page. This page publishes the measurement records and original JSON metadata. The results show consistent effective write rates at both resolutions, with ten verified captures. The 230400 baud 8N1 theoretical payload ceiling is 23.04 kB/s before protocol overhead.

