# S1 wireless PIR bench test (no aircraft commands)

The original `COM9` field-trial app and drone mission are unchanged. This test
sketch extends the working PIR firmware (`GPIO4`) to report `MOTION` and `CLEAR`
over a local 2.4 GHz Wi-Fi network. `receiver.py` listens on the laptop, prints
the events and saves them in the ignored `events_test.jsonl`. It cannot arm or
control the drone.

## 1. Set up the network

Use a private 2.4 GHz router or a Windows Mobile Hotspot configured for 2.4 GHz.
The laptop and sensor must be on that **same local network**; internet access is
not needed. Run `ipconfig` in PowerShell to find the laptop IPv4 address on that
network. Do not copy the camera's IP: the Arduino sketch needs the **laptop's**
IP. If the Windows firewall prompts for Python, allow it on **Private** networks
only. Keep the receiver's PowerShell window open for the test.

## 2. Start the laptop receiver

From the repository folder in PowerShell:

```powershell
$env:S1_TEST_TOKEN = py -c "import secrets; print(secrets.token_hex(16))"
$env:S1_TEST_TOKEN
py .\sensor_wifi_test\receiver.py
```

Copy the printed token into the Arduino sketch on **your own machine**.
Never post the token or Wi-Fi password in a chat or Git repository.
After restarting the receiver, reuse the **same token** stored on the ESP32;
do not generate a new one unless you also reflash the ESP32.

## 3. Upload with Arduino IDE

Back up the working sensor sketch first. Open
`S1_PIR_WiFi_Test/S1_PIR_WiFi_Test.ino`. Set `WIFI_SSID`, `WIFI_PASSWORD`,
`RECEIVER_URL` (for example `http://192.168.137.1:8766/sensor`, but use your
actual laptop IP) and `SENSOR_TOKEN` to the same secret from step 2. Do not
commit the modified sketch containing credentials. Select your ESP32 board and
the actual COM port, upload, then temporarily open Serial Monitor at 115200 baud.
It should show `S1 WIFI TEST: connected; IP=...` and `laptop ACK ...`.

Once uploaded, unplug from the laptop. Power the board from a 5 V USB power
bank, keeping the PIR's existing VCC/OUT/GND wiring unchanged. Wi-Fi still
works without the USB data connection. The Serial Monitor will disconnect, but
the laptop receiver should print `S1 MOTION` and `S1 CLEAR` when the PIR changes.
Allow time for PIR warm-up. Test at least ten motion/clear cycles and compare
the receiver output with `events_test.jsonl`.

## Failure checks

- No Wi-Fi connection: verify SSID, password, 2.4 GHz, and hotspot client access.
- Connected but no ACK: verify laptop IPv4, port 8766, receiver running, matching
  token, and Windows firewall Private-network rule. A duplicate request is
  acknowledged without logging an extra event.
- Power bank shuts off or ESP32 resets: verify its 5 V supply and the PIR's
  specified operating voltage; this test does not determine battery runtime.
- If Wi-Fi is down, up to eight changes are buffered in RAM. An outage, power
  loss, or queue overflow can still lose events. **Do not use this bench sketch
  as a validated flight trigger.**

The receiver does not know the sensor's GPS location. Phone location
registration and actual aircraft dispatch are separate later steps.
