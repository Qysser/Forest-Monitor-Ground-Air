<img src="assets/forest_guard_color.svg" alt="Forest Guard official shield and palm logo" width="88" align="right">

# Forest Monitor — Ground–Air

> **Academic research prototype — engineering baseline frozen for academic documentation.**

## Current milestone — 30 December 2026

**ForestGuard Desktop 1.5.11: partial outdoor camera/SD field validation; academic documentation freeze.** The onboard trace records six successful automatic arrival-triggered photographs at 1024 × 768, followed by an incomplete seventh and a bounded hold stop. The operator reported battery exhaustion; no corresponding DataFlash BIN was supplied. Earlier ground tests demonstrated photo retrieval and desktop AI analysis; the outdoor test does not establish wildfire classification accuracy.

[Field evidence and images](evidence/field-trial-2026-12-30/README.md) · [Pinned baseline and archive](docs/archive/INDEX.md) · [Release 1.5.11](docs/FORESTGUARD_1.5.11_RELEASE.md) · [Visual AI study](https://github.com/Qysser/UAV-Forest-Smoke-Classification).

**Current deployment:** see `desktop/distribution/`, `firmware/camera-dyn2-flight/` and the unchanged `desktop/update-channel.json`. The branch's earlier implementation and setup notes below are historical context, not instructions for the current aircraft release.

## Project objective

Forest Guard is an academic research project for persistent autonomous environmental monitoring. Its target architecture combines automatic observations, context analysis and continuous environmental database updates, with exceptional intervention for fire response, maintenance and unresolved uncertainty.

## Development branch: phone locations and image review

The original field-trial commit remains the reference version. This branch adds:

- A local `sensors.json` registry. S1 starts with the previous coordinates; updates are saved between application runs. The current real-flight path still responds only to S1. Other sensor IDs can be registered but do not launch missions.
- An opt-in phone page on the same local network. Press **Start phone sensor page** and open the URL shown in the desktop app. Register S1 while beside it, then independently check the displayed coordinates on a map. The phone browser's automatic GPS button normally requires HTTPS; this local HTTP page always supports manual coordinate entry from a map app. The page uses a random session token, but local HTTP is not encrypted. Use a trusted private network.
- The real mission snapshots the registered S1 coordinates when a motion alert arrives. The existing fresh GPS, autopilot parameter and 100 m route checks remain. Changing a sensor location is refused while the aircraft is active or automatic S1 dispatch is enabled.
- An **optional**, default-off 18-second `LOITER_TIME` at S1. When a camera address is configured and the camera serves the standard Espressif CameraWebServer endpoints, mission item 2 triggers a background worker: wait 3 seconds, request three JPEG stills, then save roughly five seconds of the MJPEG stream to MP4 on the laptop. Failed capture does not modify the aircraft's onboard route. The new hold and camera path have not been validated in flight; the saved field-trial mission remains unchanged when the box is off.
- A photo review path using the user's separate MobileNetV3-Small checkpoint. Press **Select smoke model**, then **Review photos**, or select photos on the phone page. Two images classified as smoke produce a red **POSSIBLE FIRE** notice for incident assessment. Two images classified as no smoke produce **No smoke detected in received images**, for the received image set.
- A local notification log (`notifications.jsonl`) and phone page showing launch, arrival, image assessment and video availability while the page is open. This page polls the ground app; it does not provide background operating-system push notifications. Images and videos are saved under `captures/` and can be opened from the phone page. The desktop app can attach an existing MP4 manually.

### Model setup

Use the Python environment that already runs the separate smoke classifier and has `torch`, `torchvision`, and Pillow installed, plus the packages in `requirements.txt`. Choose the actual `smoke_new_photos.pt` checkpoint in the desktop app; the selected path is saved in `settings.json`. The classifier source is in `smoke_review.py`. The model checkpoint and dataset are not copied into this repository.

### Camera upload interface

The phone page also accepts authenticated uploads using `POST /upload?token=<session-token>` with a raw JPEG (`Content-Type: image/jpeg`), PNG or MP4 body. It returns a JSON file name. JPEG/PNG uploads are classified automatically when a checkpoint is selected; MP4 is available for operator review. Photo limit: 20 MB; MP4 limit: 100 MB. The token is in the phone URL.

### Existing ESP32 camera server

This branch uses the camera's existing Wi-Fi server, if it runs Espressif's Arduino `CameraWebServer` sketch. Enter its IP address or HTTP URL in the desktop app and press **Save camera URL**, then **Test photo** while the aircraft is on the bench. The input now accepts an IP alone, a base URL, a `/capture` URL, or the standard `/stream` URL on the following port, and normalizes it to the base address. The laptop must reach the camera over Wi-Fi at the target. `requirements-camera.txt` adds OpenCV for MP4 recording. It is installed separately using the same Python environment as the app.

The camera on the small drone is an **ESP32-CAM with OV2640**, programmed using Arduino IDE. This HTTP client does not depend on camera pin assignments, but the currently working Arduino sketch must already have the correct pins and Wi-Fi setup for that board. No camera firmware is flashed by this branch. If the running firmware does not expose these endpoints, the application will show a capture failure; adapting its firmware remains necessary. The five-second MP4 writer and Wi-Fi link have not been tested with the actual board.

### Verification

`python -m unittest -v test_field_mission.py test_mobile_and_review.py test_camera_capture.py` checks mission construction/readback with a mocked MAVLink connection, sensor persistence, token access and media upload, and fetches JPEG images from a local test server. These checks do **not** validate the new hold in flight, the MP4 writer on the actual ESP32 stream, the smoke model on field images, or airborne Wi-Fi coverage.

This repository preserves the **Forest_Monitor_Field_Trial** version of the ground station. The project connects an ESP32/PIR ground alert to an ArduPilot quadcopter mission. The repository preserves the field-trial implementation and its original mission logic.

## Current implementation

- Read `SENSOR=S1;EVENT=MOTION` and `SENSOR=S1;EVENT=CLEAR` from the ESP32 over serial (`COM9`, 115200 baud).
- Connect to the aircraft through wireless MAVLink telemetry (`COM11`).
- Associate S1 with coordinates saved locally in `sensors.json` (initialized from the earlier fixed location).
- After an enabled motion alert and required checks, upload and verify an onboard AUTO mission: take off, visit S1, fly a small square around it, and return to the recorded launch location by RTL.
- Log sensor events locally in `events.jsonl` (ignored by Git).

**Scope:** PIR detects motion, not fire. This branch can review imported images, receive uploads and request media from a compatible reachable camera server. It does not provide obstacle avoidance, LoRa ground stations, wireless charging, or an airborne communications relay.

## Run on Windows

```powershell
py -m pip install -r requirements.txt
py -m pip install -r requirements-camera.txt
py app.py
```

Close any other software holding `COM9` or `COM11`. Read [the original field-trial instructions](README_AR.txt) for the mission requirements and parameter checks. The document records the original experimental setup.

## Tests

```powershell
py -m unittest test_field_mission.py test_mobile_and_review.py test_camera_capture.py
```

The automated tests use mocked MAVLink connections.

## Repository hygiene

Runtime logs, camera captures, phone token, and local configuration files are excluded by `.gitignore`.

## Next research steps

Bench-test the camera server and MP4 output, verify the optional hold mission in a controlled environment, add wildfire-relevant air measurements, measure alert-to-evidence latency and energy use, and compare ground-only with ground-plus-air confirmation. Keep prospective features distinct from measured results.
