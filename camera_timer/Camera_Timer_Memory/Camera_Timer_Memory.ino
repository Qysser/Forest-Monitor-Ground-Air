#include <Arduino.h>
#include "esp_camera.h"
#include <WiFi.h>
#include <WebServer.h>
#include <cstring>
#include "esp_heap_caps.h"

// ===========================
// Select camera model in board_config.h
// ===========================
#include "board_config.h"

// ===========================
// Enter your WiFi credentials
// ===========================
const char *ssid = "YOUR_WIFI_NAME";
const char *password = "YOUR_WIFI_PASSWORD";
// Set locally to the same value configured in the laptop app. Do not commit it.
const char *cameraKey = "CHANGE_THIS_LOCAL_KEY";

void startCameraServer();
void setupLedFlash();

// Volatile offline image buffer. All images disappear on reset or power loss.
static bool cameraReady = false;
static bool memoryReady = false;
static bool serverStarted = false;
static WebServer archive(82);
static bool recording = false;
static unsigned long recordingStarted = 0, lastShot = 0;
static unsigned long recordingDuration = 180000, shotInterval = 3000;
static unsigned imageCount = 0;
static uint32_t nextImageId = 0;
static size_t storedBytes = 0, storageLimit = 0;
struct StoredPhoto { char name[16]; uint8_t *data; size_t length; };
static StoredPhoto photos[100] = {};
static unsigned photoCount = 0;

static int findPhoto(const String &name) {
  for (unsigned i = 0; i < photoCount; ++i)
    if (name == photos[i].name) return static_cast<int>(i);
  return -1;
}

bool authorized() {
  if (strcmp(cameraKey, "CHANGE_THIS_LOCAL_KEY") == 0 ||
      !archive.hasHeader("X-Camera-Key") || archive.header("X-Camera-Key") != cameraKey) {
    archive.send(403, "text/plain", "Camera key not configured or invalid");
    return false;
  }
  return true;
}

void startArchive() {
  const char *headers[] = {"X-Camera-Key"};
  archive.collectHeaders(headers, 1);
  archive.on("/arm", HTTP_POST, []() {
    if (!authorized()) return;
    if (!cameraReady || !memoryReady) { archive.send(503, "text/plain", "Camera or PSRAM unavailable"); return; }
    if (recording) { archive.send(409, "text/plain", "Timer already running"); return; }
    if (photoCount) { archive.send(409, "text/plain", "Retrieve and acknowledge previous images first"); return; }
    unsigned long seconds = archive.arg("duration").toInt();
    unsigned long interval = archive.arg("interval").toInt();
    if (seconds < 10 || seconds > 300 || interval < 1 || interval > 10) {
      archive.send(400, "text/plain", "duration 10..300 seconds; interval 1..10 seconds"); return;
    }
    recordingDuration = seconds * 1000UL;
    shotInterval = interval * 1000UL;
    recordingStarted = millis();
    lastShot = recordingStarted - shotInterval;
    imageCount = 0;
    recording = true;
    archive.send(200, "text/plain", "Timer armed; volatile PSRAM capture started");
  });
  archive.on("/storage", HTTP_GET, []() {
    if (!authorized()) return;
    archive.send(200, "text/plain", "PSRAM_VOLATILE");
  });
  archive.on("/stop", HTTP_POST, []() {
    if (!authorized()) return;
    recording = false;
    archive.send(200, "text/plain", "Capture stopped; photos ready to transfer");
  });
  archive.on("/files", HTTP_GET, []() {
    if (!authorized()) return;
    if (!memoryReady) { archive.send(503, "text/plain", "PSRAM unavailable"); return; }
    String out = "";
    for (unsigned i = 0; i < photoCount; ++i) out += String(photos[i].name) + "\n";
    archive.send(200, "text/plain", out);
  });
  archive.on("/photo", HTTP_GET, []() {
    if (!authorized()) return;
    String name = archive.arg("name");
    int index = findPhoto(name);
    if (index < 0) { archive.send(404, "text/plain", "Not found"); return; }
    StoredPhoto &photo = photos[index];
    archive.setContentLength(photo.length);
    archive.send(200, "image/jpeg", "");
    archive.sendContent(reinterpret_cast<const char *>(photo.data), photo.length);
  });
  archive.on("/ack", HTTP_POST, []() {
    if (!authorized()) return;
    if (recording) { archive.send(409, "text/plain", "Capture still active"); return; }
    int index = findPhoto(archive.arg("name"));
    if (index < 0) { archive.send(404, "text/plain", "Not found"); return; }
    storedBytes -= photos[index].length;
    free(photos[index].data);
    for (unsigned i = static_cast<unsigned>(index); i + 1 < photoCount; ++i) photos[i] = photos[i + 1];
    --photoCount;
    photos[photoCount] = {};
    archive.send(200, "text/plain", "Acknowledged");
  });
  archive.begin();
}

void saveBenchImage() {
  if (!cameraReady || !memoryReady) {
    Serial.println("FG_TEST: camera or PSRAM not ready");
    return;
  }
  if (photoCount >= 100 || nextImageId > 9999) { Serial.println("FG_TEST: image limit reached"); recording = false; return; }
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) { Serial.println("FG_TEST: camera capture failed"); return; }
  if (fb->format != PIXFORMAT_JPEG || fb->len < 4 || fb->buf[0] != 0xff || fb->buf[1] != 0xd8 || fb->buf[fb->len-2] != 0xff || fb->buf[fb->len-1] != 0xd9) {
    Serial.println("FG_TEST: incomplete JPEG"); esp_camera_fb_return(fb); return;
  }
  if (fb->len > storageLimit - storedBytes) {
    Serial.printf("FG_TEST: PSRAM archive full after %u photos\n", photoCount);
    recording = false;
    esp_camera_fb_return(fb);
    return;
  }
  uint8_t *copy = static_cast<uint8_t *>(heap_caps_malloc(fb->len, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
  if (!copy) {
    Serial.println("FG_TEST: PSRAM allocation failed; capture stopped");
    recording = false;
    esp_camera_fb_return(fb);
    return;
  }
  memcpy(copy, fb->buf, fb->len);
  StoredPhoto &photo = photos[photoCount++];
  snprintf(photo.name, sizeof(photo.name), "FG_%04lu.jpg", static_cast<unsigned long>(nextImageId++));
  photo.data = copy;
  photo.length = fb->len;
  storedBytes += fb->len;
  Serial.printf("FG_TEST: buffered %s | %u bytes | total %u/%u bytes\n", photo.name,
                static_cast<unsigned>(photo.length), static_cast<unsigned>(storedBytes), static_cast<unsigned>(storageLimit));
  esp_camera_fb_return(fb);
}

void setup() {
  Serial.begin(115200);
  Serial.setDebugOutput(true);
  Serial.println();

  camera_config_t config;
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;
  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;
  config.xclk_freq_hz = 20000000;
  config.frame_size = FRAMESIZE_UXGA;
  config.pixel_format = PIXFORMAT_JPEG;  // for streaming
  //config.pixel_format = PIXFORMAT_RGB565; // for face detection/recognition
  config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  config.fb_location = CAMERA_FB_IN_PSRAM;
  config.jpeg_quality = 12;
  config.fb_count = 1;
  config.jpeg_buffer_size = 0;

  // if PSRAM IC present, init with UXGA resolution and higher JPEG quality
  //                      for larger pre-allocated frame buffer.
  if (config.pixel_format == PIXFORMAT_JPEG) {
    if (psramFound()) {
      config.jpeg_quality = 10;
      config.fb_count = 2;
      config.grab_mode = CAMERA_GRAB_LATEST;
    } else {
      // Limit the frame size when PSRAM is not available
      config.frame_size = FRAMESIZE_SVGA;
      config.fb_location = CAMERA_FB_IN_DRAM;
    }
  } else {
    // Best option for face detection/recognition
    config.frame_size = FRAMESIZE_240X240;
#if CONFIG_IDF_TARGET_ESP32S3
    config.fb_count = 2;
#endif
  }

#if defined(CAMERA_MODEL_ESP_EYE)
  pinMode(13, INPUT_PULLUP);
  pinMode(14, INPUT_PULLUP);
#endif

  // camera init
  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("Camera init failed with error 0x%x", err);
    return;
  }

  cameraReady = true;
  sensor_t *s = esp_camera_sensor_get();
  // initial sensors are flipped vertically and colors are a bit saturated
  if (s->id.PID == OV3660_PID) {
    s->set_vflip(s, 1);        // flip it back
    s->set_brightness(s, 1);   // up the brightness just a bit
    s->set_saturation(s, -2);  // lower the saturation
  }
  // drop down frame size for higher initial frame rate
  if (config.pixel_format == PIXFORMAT_JPEG) {
    s->set_framesize(s, FRAMESIZE_QVGA);
  }

#if defined(CAMERA_MODEL_M5STACK_WIDE) || defined(CAMERA_MODEL_M5STACK_ESP32CAM)
  s->set_vflip(s, 1);
  s->set_hmirror(s, 1);
#endif

#if defined(CAMERA_MODEL_ESP32S3_EYE)
  s->set_vflip(s, 1);
#endif

// Setup LED FLash if LED pin is defined in camera_pins.h
#if defined(LED_GPIO_NUM)
  setupLedFlash();
#endif

  size_t freePsram = ESP.getFreePsram();
  // Keep at least 1 MiB or one third of remaining PSRAM for camera and Wi-Fi.
  size_t reserve = freePsram / 3;
  if (reserve < 1024UL * 1024UL) reserve = 1024UL * 1024UL;
  if (freePsram > reserve + 64UL * 1024UL) {
    storageLimit = freePsram - reserve;
    memoryReady = true;
  }
  Serial.printf("FG_MEMORY: flash=%u, psram=%u, free=%u, image_capacity=%u bytes\n",
                ESP.getFlashChipSize(), ESP.getPsramSize(), static_cast<unsigned>(freePsram),
                static_cast<unsigned>(storageLimit));
  Serial.println("FG_TEST: close any active camera stream, then send S for one volatile image");
  if (strcmp(ssid, "YOUR_WIFI_NAME") != 0) {
    WiFi.mode(WIFI_STA);
    WiFi.begin(ssid, password);
    WiFi.setSleep(false);
  }
}

void loop() {
  if (cameraReady && !serverStarted && WiFi.status() == WL_CONNECTED) {
    startCameraServer();
    startArchive();
    serverStarted = true;
    Serial.print("Camera Ready! http://"); Serial.println(WiFi.localIP());
  }
  if (serverStarted && WiFi.status() == WL_CONNECTED) archive.handleClient();
  if (recording) {
    unsigned long now = millis();
    if (now - recordingStarted >= recordingDuration || imageCount >= 100) {
      recording = false;
      Serial.printf("FG_TIMER: stopped after %u attempts\n", imageCount);
    } else if (now - lastShot >= shotInterval) {
      lastShot = now;
      ++imageCount;
      saveBenchImage();
    }
  }
  if (Serial.available()) {
    char c = Serial.read();
    if (c == 's' || c == 'S') saveBenchImage();
  }
  delay(25);
}
