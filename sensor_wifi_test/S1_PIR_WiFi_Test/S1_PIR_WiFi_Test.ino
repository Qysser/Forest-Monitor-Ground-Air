// S1 bench test only. The laptop test receiver NEVER commands an aircraft.
// Set these four values locally before upload. Never commit your passwords/token.
#include <WiFi.h>
#include <HTTPClient.h>

const char *WIFI_SSID = "YOUR_2_4_GHZ_WIFI";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char *RECEIVER_URL = "http://LAPTOP_IPV4:8766/sensor";
const char *SENSOR_TOKEN = "YOUR_PRIVATE_TEST_TOKEN";

const int PIR_PIN = 4;  // Confirmed by the existing working S1 sketch.
const unsigned long WIFI_RETRY_MS = 5000;
const unsigned long SEND_RETRY_MS = 2500;
const unsigned int QUEUE_CAPACITY = 8;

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
unsigned long lastWiFiAttempt = 0;
unsigned long lastSendAttempt = 0;
bool wasConnected = false;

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
  if (!count || WiFi.status() != WL_CONNECTED) return;
  WiFiClient client;
  HTTPClient http;
  if (!http.begin(client, RECEIVER_URL)) {
    Serial.println("S1 WIFI TEST: invalid receiver URL");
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
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIR_PIN, INPUT);
  bootId = esp_random();
  Serial.println("FOREST_MONITOR_READY");
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  lastWiFiAttempt = millis();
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
  }
  if (!connected && wasConnected) Serial.println("S1 WIFI TEST: disconnected");
  wasConnected = connected;
  const unsigned long now = millis();
  if (!connected && now - lastWiFiAttempt >= WIFI_RETRY_MS) {
    WiFi.reconnect();
    lastWiFiAttempt = now;
  }
  if (connected && count && now - lastSendAttempt >= SEND_RETRY_MS) {
    lastSendAttempt = now;
    sendOldest();
  }
  delay(100);
}
