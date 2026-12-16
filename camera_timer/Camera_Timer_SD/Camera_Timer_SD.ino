#include <Arduino.h>
#include "esp_camera.h"
#include <WiFi.h>
#include <FS.h>
#include <SD_MMC.h>
#include <WebServer.h>
#include <cstring>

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

// Manual bench-only capture. No timed capture or flight integration.
static bool cameraReady = false;
static bool sdReady = false;
static bool serverStarted = false;
static WebServer archive(82);
static bool recording = false;
static unsigned long recordingStarted = 0, lastShot = 0;
static unsigned long recordingDuration = 180000, shotInterval = 3000;
static unsigned imageCount = 0;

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
    if (!cameraReady || !sdReady) { archive.send(503, "text/plain", "Camera or SD unavailable"); return; }
    if (recording) { archive.send(409, "text/plain", "Timer already running"); return; }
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
    archive.send(200, "text/plain", "Timer armed; local SD recording started");
  });
  archive.on("/files", HTTP_GET, []() {
    if (!authorized()) return;
    if (!sdReady) { archive.send(503, "text/plain", "SD unavailable"); return; }
    String out = "";
    File root = SD_MMC.open("/");
    if (!root) { archive.send(503, "text/plain", "SD read failed"); return; }
    File f = root.openNextFile();
    while (f) {
      String name = String(f.name());
      if (name.startsWith("/")) name.remove(0, 1);
      if (!f.isDirectory() && name.startsWith("FG_") && name.endsWith(".jpg")) out += name + "\n";
      f.close();
      if (out.length() > 12000) break;
      f = root.openNextFile();
    }
    root.close();
    archive.send(200, "text/plain", out);
  });
  archive.on("/photo", HTTP_GET, []() {
    if (!authorized()) return;
    String name = archive.arg("name");
    if (!name.startsWith("FG_") || !name.endsWith(".jpg") || name.length() > 32 ||
        name.indexOf('/') >= 0 || name.indexOf('\\') >= 0 || name.indexOf("..") >= 0) {
      archive.send(400, "text/plain", "Invalid image name"); return;
    }
    File file = SD_MMC.open("/" + name, FILE_READ);
    if (!file) { archive.send(404, "text/plain", "Not found"); return; }
    archive.streamFile(file, "image/jpeg");
    file.close();
  });
  archive.begin();
}

void saveBenchImage() {
  if (!cameraReady || !sdReady) {
    Serial.println("FG_TEST: camera or SD not ready");
    return;
  }
  char path[40];
  bool freeName = false;
  for (unsigned i = 0; i < 10000; i++) {
    snprintf(path, sizeof(path), "/FG_%04u.jpg", i);
    if (!SD_MMC.exists(path)) { freeName = true; break; }
  }
  if (!freeName) { Serial.println("FG_TEST: no free test filename"); return; }
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) { Serial.println("FG_TEST: camera capture failed"); return; }
  if (fb->format != PIXFORMAT_JPEG || fb->len < 4 || fb->buf[0] != 0xff || fb->buf[1] != 0xd8 || fb->buf[fb->len-2] != 0xff || fb->buf[fb->len-1] != 0xd9) {
    Serial.println("FG_TEST: incomplete JPEG"); esp_camera_fb_return(fb); return;
  }
  File file = SD_MMC.open(path, FILE_WRITE);
  if (!file) { Serial.println("FG_TEST: cannot open new file"); esp_camera_fb_return(fb); return; }
  size_t written = file.write(fb->buf, fb->len);
  file.close();
  File check = SD_MMC.open(path, FILE_READ);
  bool ok = check && written == fb->len && check.size() == fb->len;
  uint8_t buf[512];
  size_t offset = 0;
  while (ok && offset < fb->len) {
    size_t n = fb->len - offset;
    if (n > sizeof(buf)) n = sizeof(buf);
    if (check.read(buf, n) != n || memcmp(buf, fb->buf + offset, n) != 0) { ok = false; break; }
    offset += n;
  }
  if (check) check.close();
  if (ok) Serial.printf("FG_TEST: PASS %s | %u bytes | readback matched\n", path, (unsigned)written);
  else { SD_MMC.remove(path); Serial.printf("FG_TEST: FAIL %s | write or readback mismatch\n", path); }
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

  // 1-bit SD mode for the AI-Thinker built-in card slot. Never auto-format.
  sdReady = SD_MMC.begin("/sdcard", true, false) && SD_MMC.cardType() != CARD_NONE;
  if (sdReady) Serial.printf("FG_TEST: SD mounted | %llu MB\n", (unsigned long long)(SD_MMC.cardSize() / (1024ULL * 1024ULL)));
  else Serial.println("FG_TEST: SD mount failed; no formatting performed");
  Serial.println("FG_TEST: close any active camera stream, then send S for one test image");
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
