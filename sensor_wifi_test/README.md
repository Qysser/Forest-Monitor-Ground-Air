# S1 wireless PIR bench test (no aircraft commands)

The original `COM9` field-trial app and drone mission are unchanged. This test
sketch extends the working PIR firmware (`GPIO4`) to report `MOTION` and `CLEAR`
over a local 2.4 GHz Wi-Fi network. `receiver.py` listens on the laptop, prints
the events and saves them in the ignored `events_test.jsonl`. It cannot arm or
control the drone.

## 1. Set up the network

Use a private 2.4 GHz router or a Windows Mobile Hotspot configured for 2.4 GHz.
The laptop and sensor must be on that **same local network**; internet access is
not needed. The sensor discovers the laptop over a UDP broadcast, so its IP may
change. The hotspot/router must allow local devices to talk to one another (no
client/AP isolation). If the Windows firewall prompts for Python, allow it on
**Private** networks only. Discovery uses UDP 8767 and alerts use TCP 8766;
both must be allowed on the private network. Keep the receiver running.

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
and `SENSOR_TOKEN` to the same secret from step 2. There is no laptop IP to
set in the sketch. Do not
commit the modified sketch containing credentials. Select your ESP32 board and
the actual COM port, upload, then temporarily open Serial Monitor at 115200 baud.
It should show `S1 WIFI TEST: connected; IP=...`,
`laptop discovered at ...`, and `laptop ACK ...`.

Once uploaded, unplug from the laptop. Power the board from a 5 V USB power
bank, keeping the PIR's existing VCC/OUT/GND wiring unchanged. Wi-Fi still
works without the USB data connection. The Serial Monitor will disconnect, but
the laptop receiver should print `S1 MOTION` and `S1 CLEAR` when the PIR changes.
Allow time for PIR warm-up. Test at least ten motion/clear cycles and compare
the receiver output with `events_test.jsonl`.

## Failure checks

- No Wi-Fi connection: verify SSID and password character for character,
  2.4 GHz network (the standard ESP32 cannot join a 5 GHz-only hotspot),
  hotspot visibility, and compatible security mode. The sketch logs a
  disconnect reason and periodic Wi-Fi status. If it stays offline for 30
  seconds, it cancels the attempt before trying again, so retries continue.
  `MOTION` and `CLEAR`
  appearing in Serial Monitor only prove the PIR is working; they do not prove
  Wi-Fi connection.
- Connected but no `laptop discovered`: verify UDP 8767 is permitted through
  Windows firewall on the private network and client isolation is off.
- Discovered but no ACK: verify TCP 8766, receiver running, matching token,
  and Windows firewall Private-network rule. A duplicate request is
  acknowledged without logging an extra event. If the laptop IP changes, the
  sketch rediscovers it after the first failed send; the event stays queued.
- Power bank shuts off or ESP32 resets: verify its 5 V supply and the PIR's
  specified operating voltage; this test does not determine battery runtime.
- If Wi-Fi is down, up to eight changes are buffered in RAM. An outage, power
  loss, or queue overflow can still lose events. **Do not use this bench sketch
  as a validated flight trigger.**

The receiver does not know the sensor's GPS location. Phone location
registration and actual aircraft dispatch are separate later steps.
