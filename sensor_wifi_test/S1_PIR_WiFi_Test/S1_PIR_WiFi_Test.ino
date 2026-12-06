// S1 bench test only. The laptop test receiver NEVER commands an aircraft.
// Set these three values locally before upload. Never commit your passwords/token.
#include <WiFi.h>
#include <WiFiUdp.h>
#include <HTTPClient.h>

const char *WIFI_SSID = "YOUR_2_4_GHZ_WIFI";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char *SENSOR_TOKEN = "YOUR_PRIVATE_TEST_TOKEN";

const int PIR_PIN = 4;  // Confirmed by the existing working S1 sketch.
const unsigned long WIFI_STATUS_MS = 10000;
const unsigned long WIFI_RESTART_MS = 30000;
const unsigned long SEND_RETRY_MS = 2500;
const unsigned long DISCOVERY_RETRY_MS = 3000;
const unsigned int QUEUE_CAPACITY = 8;
const unsigned int DISCOVERY_PORT = 8767;

struct Event {
  bool motion;
  uint32_t sequence;
};

Event events[QUEUE_CAPACITY];
unsigned int head = 0;
unsigned int count = 0;
uint32_t bootId;
uint32_t nextSequence = 1;
int previousState = -1;
unsigned long lastWiFiStatus = 0;
unsigned long wifiOfflineSince = 0;
unsigned long lastSendAttempt = 0;
bool wasConnected = false;
WiFiUDP discovery;
IPAddress receiverIP;
bool receiverFound = false;
unsigned long lastDiscoveryAttempt = 0;

void onWiFiEvent(WiFiEvent_t event, WiFiEventInfo_t info) {
  if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
    Serial.printf("S1 WIFI TEST: Wi-Fi disconnected (reason=%u)\n",
                  info.wifi_sta_disconnected.reason);
  }
}

void discoverReceiver(unsigned long now) {
  if (receiverFound || !count || WiFi.status() != WL_CONNECTED ||
      now - lastDiscoveryAttempt < DISCOVERY_RETRY_MS) return;
  lastDiscoveryAttempt = now;
  IPAddress local = WiFi.localIP();
  IPAddress mask = WiFi.subnetMask();
  IPAddress broadcast(local[0] | (uint8_t)~mask[0],
                      local[1] | (uint8_t)~mask[1],
                      local[2] | (uint8_t)~mask[2],
                      local[3] | (uint8_t)~mask[3]);
  if (discovery.beginPacket(broadcast, DISCOVERY_PORT)) {
    discovery.print(String("S1_DISCOVER ") + String(bootId, HEX) + " " + SENSOR_TOKEN);
    discovery.endPacket();
  }
}

void pollDiscovery() {
  int bytes = discovery.parsePacket();
  if (bytes <= 0) return;
  char reply[160];
  int size = discovery.read(reply, sizeof(reply) - 1);
  if (size <= 0) return;
  reply[size] = '\0';
  String expected = String("S1_RECEIVER ") + String(bootId, HEX) + " " + SENSOR_TOKEN;
  if (discovery.remotePort() == DISCOVERY_PORT && expected == reply) {
    receiverIP = discovery.remoteIP();
    receiverFound = true;
    Serial.print("S1 WIFI TEST: laptop discovered at ");
    Serial.println(receiverIP);
  }
}

void enqueue(bool motion) {
  if (count == QUEUE_CAPACITY) {
    Serial.println("S1 WIFI TEST: QUEUE FULL; event not sent");
    return;
  }
  unsigned int index = (head + count) % QUEUE_CAPACITY;
  events[index] = {motion, nextSequence++};
  ++count;
}

void sendOldest() {
  if (!count || !receiverFound || WiFi.status() != WL_CONNECTED) return;
  WiFiClient client;
  HTTPClient http;
  String url = String("http://") + receiverIP.toString() + ":8766/sensor";
  if (!http.begin(client, url)) {
    Serial.println("S1 WIFI TEST: receiver address unavailable");
    receiverFound = false;
    return;
  }
  http.setTimeout(2000);
  http.addHeader("Content-Type", "text/plain");
  http.addHeader("X-Sensor-Token", SENSOR_TOKEN);
  http.addHeader("X-Boot-ID", String(bootId, HEX));
  http.addHeader("X-Sequence", String(events[head].sequence));
  const String line = events[head].motion ? "SENSOR=S1;EVENT=MOTION" : "SENSOR=S1;EVENT=CLEAR";
  const int status = http.POST(line);
  http.end();
  if (status == 200) {
    Serial.println("S1 WIFI TEST: laptop ACK " + line);
    head = (head + 1) % QUEUE_CAPACITY;
    --count;
  } else {
    Serial.printf("S1 WIFI TEST: send failed (%d); will retry\n", status);
    receiverFound = false;  // Find the laptop again if its address changed.
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIR_PIN, INPUT);
  bootId = esp_random();
  Serial.println("FOREST_MONITOR_READY");
  WiFi.mode(WIFI_STA);
  WiFi.onEvent(onWiFiEvent);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.println("S1 WIFI TEST: joining Wi-Fi; check SSID, password and 2.4 GHz");
}

void loop() {
  int state = digitalRead(PIR_PIN);
  if (state != previousState) {
    const bool motion = state == HIGH;
    const char *line = motion ? "SENSOR=S1;EVENT=MOTION" : "SENSOR=S1;EVENT=CLEAR";
    Serial.println(line);  // Preserve the original diagnostic output.
    enqueue(motion);
    previousState = state;
  }

  const bool connected = WiFi.status() == WL_CONNECTED;
  if (connected && !wasConnected) {
    Serial.print("S1 WIFI TEST: connected; IP=");
    Serial.println(WiFi.localIP());
    receiverFound = false;
    discovery.stop();
    discovery.begin(8768);
  }
  if (!connected && wasConnected) {
    Serial.println("S1 WIFI TEST: disconnected");
    receiverFound = false;
    discovery.stop();
  }
  wasConnected = connected;
  const unsigned long now = millis();
  if (!connected && now - lastWiFiStatus >= WIFI_STATUS_MS) {
    Serial.printf("S1 WIFI TEST: waiting for Wi-Fi (status=%d)\n", WiFi.status());
    lastWiFiStatus = now;
  }
  if (!connected) {
    if (!wifiOfflineSince) wifiOfflineSince = now;
    if (now - wifiOfflineSince >= WIFI_RESTART_MS) {
      Serial.println("S1 WIFI TEST: restarting Wi-Fi attempt after 30 seconds");
      WiFi.disconnect(false, false);  // Cancel an unfinished attempt before starting another.
      delay(200);
      WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
      wifiOfflineSince = millis();
    }
  } else {
    wifiOfflineSince = 0;
  }
  if (connected) {
    pollDiscovery();
    discoverReceiver(now);
  }
  if (connected && count && now - lastSendAttempt >= SEND_RETRY_MS) {
    lastSendAttempt = now;
    sendOldest();
  }
  delay(100);
}
