# Forest Monitor — Ground–Air

> **Research prototype — incomplete and under active development.** The reported field trial demonstrates the PIR-triggered flight sequence; new phone registration, imaging workflow and smoke review require separate validation before field use.

## Development branch: phone locations and image review

The original successful field-trial commit remains the reference version. This branch is an **unflown development candidate**. It adds:

- A local `sensors.json` registry. S1 starts with the previous coordinates; updates are saved between application runs. The current real-flight path still responds only to S1. Other sensor IDs can be registered but do not launch missions.
- An opt-in phone page on the same local network. Press **Start phone sensor page** and open the URL shown in the desktop app. Register S1 while beside it, then independently check the displayed coordinates on a map. The phone browser's automatic GPS button normally requires HTTPS; this local HTTP page always supports manual coordinate entry from a map app. The page uses a random session token, but local HTTP is not encrypted. Use a trusted private network.
- The real mission snapshots the registered S1 coordinates when a motion alert arrives. The existing fresh GPS, autopilot parameter and 100 m route checks remain. Changing a sensor location is refused while the aircraft is active or automatic S1 dispatch is enabled.
- An **optional**, default-off 10-second `LOITER_TIME` at S1. This reserves roughly 3 seconds to settle and a capture window for camera integration. It has not been validated on the physical aircraft, and checking the box does not itself capture images or video. The saved field-trial mission remains unchanged when the box is off.
- A photo review path using the user's separate MobileNetV3-Small checkpoint. Press **Select smoke model**, then **Review photos**, or select photos on the phone page. Two images classified as smoke produce a red **POSSIBLE FIRE** notice that requires operator review; this is not a validated wildfire detection rate. Two images classified as no smoke produce **No smoke detected in received images**, which is limited to those images.
- A local notification log (`notifications.jsonl`) and phone page showing launch, arrival, image assessment and video availability while the page is open. This page polls the ground app; it does not provide background operating-system push notifications. Images and videos are saved under `captures/` and can be opened from the phone page. The desktop app can attach an existing MP4 manually.

### Model setup

Use the Python environment that already runs the separate smoke classifier and has `torch`, `torchvision`, and Pillow installed, plus the packages in `requirements.txt`. Choose the actual `smoke_new_photos.pt` checkpoint in the desktop app; the selected path is saved in `settings.json`. The classifier source is in `smoke_review.py`. The model checkpoint and dataset are not copied into this repository.

### Camera upload interface

The phone page also accepts authenticated uploads from a camera bridge using `POST /upload?token=<session-token>` with a raw JPEG (`Content-Type: image/jpeg`), PNG or MP4 body. It returns a JSON file name. JPEG/PNG uploads are classified automatically when a checkpoint is selected; MP4 is available for operator review. Photo limit: 20 MB; MP4 limit: 100 MB. The token is in the phone URL. **The owner reports that the aircraft ESP32 camera works, but its current firmware and communication interface have not been supplied.** This branch does not yet include ESP32 camera firmware or a command link. Automatic capture at S1 and five-second recording remain unverified until integrated and bench tested.

### Verification

`python -m unittest -v test_field_mission.py test_mobile_and_review.py` checks mission construction/readback with a mocked MAVLink connection, sensor persistence, token access and media upload. These checks do **not** validate the new hold in flight, the smoke model on field images, or ESP32 camera operation.

This repository preserves the **Forest_Monitor_Field_Trial** version of the ground station. The project connects an ESP32/PIR ground alert to an ArduPilot quadcopter mission. The owner reported successful physical field flights with this version. The application code has been copied without changing its mission logic.

## Current implementation

- Read `SENSOR=S1;EVENT=MOTION` and `SENSOR=S1;EVENT=CLEAR` from the ESP32 over serial (`COM9`, 115200 baud).
- Connect to the aircraft through wireless MAVLink telemetry (`COM11`).
- Associate S1 with coordinates saved locally in `sensors.json` (initialized from the earlier fixed location).
- After an enabled motion alert and required checks, upload and verify an onboard AUTO mission: take off, visit S1, fly a small square around it, and return to the recorded launch location by RTL.
- Log sensor events locally in `events.jsonl` (ignored by Git).

**Scope:** PIR detects motion, not fire. This branch can review imported images and receive uploads, but the drone camera is not connected to the app yet. It does not provide obstacle avoidance, LoRa ground stations, wireless charging, or an airborne communications relay.

## Run on Windows

```powershell
py -m pip install -r requirements.txt
py app.py
```

Close any other software holding `COM9` or `COM11`. Read [the original field-trial instructions](README_AR.txt) for the mission requirements and parameter checks. Those instructions were written before the reported successful field test; their introductory statement that flight had not yet been validated describes the state *when that document was created*.

## Tests

```powershell
py -m unittest test_field_mission.py
```

These tests use mocked MAVLink connections; they do not fly an aircraft. Do not confuse them with the owner's observed field test.

## Repository hygiene

The repository is currently **private**. Earlier S1 coordinates were present while the repository was public, and changing visibility cannot retract any previous copies. Runtime logs, camera captures, phone token, and local configuration files are excluded by `.gitignore`.

## Next research steps

Connect and bench-test a real camera, verify the optional hover mission in a controlled environment, add wildfire-relevant air measurements, measure alert-to-evidence latency and energy use, and compare ground-only with ground-plus-air confirmation. Keep prospective features distinct from measured results.
