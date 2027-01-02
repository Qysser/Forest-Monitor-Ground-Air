# Experiment 03 — Repeated Aerial Image Acquisition, 31 December 2026

**ForestGuard — Autonomous environmental and forest monitoring**

## Purpose

This outdoor experiment evaluated repeated, arrival-triggered image acquisition using the flight controller's embedded camera interface. The MicoAir H743 V2 running ArduPilot controls the ESP32-CAM over UART and stores each JPEG and associated JSON metadata on its onboard SD card.

The experiment was conducted after dark. The original images therefore contain very little visible landscape detail. They are included unmodified as evidence of the automatic acquisition, transfer and storage process; visual recognition performance was not evaluated in this test.

## Configuration

| Parameter | Value |
|---|---|
| Date | 31 December 2026 |
| Camera | ESP32-CAM / OV2640 |
| Flight controller | MicoAir H743 V2 |
| Acquisition implementation | TEST1511 / DYN2 (onboard arrival) |
| Mission identifier | 6166218 |
| Image resolution | 1024 × 768 |
| JPEG quality setting | 10 |
| UART baud rate | 230400 |
| Packet size | 512 bytes |
| Storage | Flight controller SD card |
| Lighting | Night / very low light |

The onboard trace records AUTO activation, arrival at mission HOLD 3, ten consecutive CAPTURE–PHOTO OK transactions, BATCH DONE 10, subsequent mission progression (including return-to-launch command 20), and a later disarmed state. The trace is an acquisition diagnostic record rather than a complete DataFlash flight log.

## Results

| Metric | Result |
|---|---:|
| Completed images / attempts | 10 / 10 |
| Integrity-verified JPEG–JSON pairs | 10 / 10 |
| JPEG size (kB) | 24.45 ± 1.83 |
| Capture-to-PHOTO OK (s) | 7.09 ± 0.55 |
| Transfer and SD write (s) | 5.01 ± 0.41 |
| SD reread verification (s) | 1.98 ± 0.15 |
| Effective write rate (kB/s) | 4.89 ± 0.06 |
| Camera acknowledgement (ms) | 36.80 ± 52.78 |
| GNSS sample age at acknowledgement (ms) | 119.2 ± 45.1 |
| First CAPTURE to final PHOTO OK (s) | 76.629 |

Values are means ± sample standard deviations across ten completed images. Decimal kB = 1000 bytes. The effective write rate is calculated separately for each image as JPEG bytes divided by write milliseconds. Capture-to-PHOTO OK is measured from the onboard diagnostic trace; SD write and reread verification are recorded separately in the JSON files.

All ten original images were fully decoded and checked against their recorded byte count, dimensions and Adler-32 checksum. All JSON records report valid GNSS at camera acknowledgement. The original coordinates and altitude estimates are preserved in the metadata; they describe the flight controller's estimated position at acknowledgement, not independently surveyed exposure positions.

## Original aerial photographs

The images below are the original, unenhanced JPEGs from the flight controller SD archive. Each can be opened at full resolution, and its original metadata is linked separately.

### FG_100128

![Original night-time aerial image FG_100128](images/FG_100128.jpg)

[Original JPEG](images/FG_100128.jpg) · [Original JSON metadata](metadata/FG_100128.json)

### FG_100129

![Original night-time aerial image FG_100129](images/FG_100129.jpg)

[Original JPEG](images/FG_100129.jpg) · [Original JSON metadata](metadata/FG_100129.json)

### FG_100130

![Original night-time aerial image FG_100130](images/FG_100130.jpg)

[Original JPEG](images/FG_100130.jpg) · [Original JSON metadata](metadata/FG_100130.json)

### FG_100131

![Original night-time aerial image FG_100131](images/FG_100131.jpg)

[Original JPEG](images/FG_100131.jpg) · [Original JSON metadata](metadata/FG_100131.json)

### FG_100132

![Original night-time aerial image FG_100132](images/FG_100132.jpg)

[Original JPEG](images/FG_100132.jpg) · [Original JSON metadata](metadata/FG_100132.json)

### FG_100133

![Original night-time aerial image FG_100133](images/FG_100133.jpg)

[Original JPEG](images/FG_100133.jpg) · [Original JSON metadata](metadata/FG_100133.json)

### FG_100134

![Original night-time aerial image FG_100134](images/FG_100134.jpg)

[Original JPEG](images/FG_100134.jpg) · [Original JSON metadata](metadata/FG_100134.json)

### FG_100135

![Original night-time aerial image FG_100135](images/FG_100135.jpg)

[Original JPEG](images/FG_100135.jpg) · [Original JSON metadata](metadata/FG_100135.json)

### FG_100136

![Original night-time aerial image FG_100136](images/FG_100136.jpg)

[Original JPEG](images/FG_100136.jpg) · [Original JSON metadata](metadata/FG_100136.json)

### FG_100137

![Original night-time aerial image FG_100137](images/FG_100137.jpg)

[Original JPEG](images/FG_100137.jpg) · [Original JSON metadata](metadata/FG_100137.json)

## Experimental records

- [Individual measurements (CSV)](measurements.csv)
- [Original onboard acquisition diagnostic trace](FGD_06166218.txt)
- [Previous outdoor acquisition experiment — 30 December 2026](https://github.com/Qysser/Forest-Monitor-Ground-Air/blob/f995c7c488422178d347262ef912a8204ffa6ec7/evidence/field-trial-2026-12-30/README.md)

The experiment demonstrates repeated onboard image acquisition and verified evidence storage under low-light conditions.
