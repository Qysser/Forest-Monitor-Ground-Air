#include <Arduino.h>
#include <esp_camera.h>
#include <cstring>
#include "board_config.h"

// FG1 UART bench candidate; one retained camera frame, checked chunks.
// UART0: GPIO3 RX <- MicoAir TX4, GPIO1 TX -> MicoAir RX4, common GND.
// No Wi-Fi, timers, or debug output on the binary image channel.
// Match the Lua PROFILE. 0 baseline, 1..3 speed-only, 4 optimized.
#ifndef FG_PROFILE
#define FG_PROFILE 0
#endif
static_assert(FG_PROFILE >= 0 && FG_PROFILE <= 4, "invalid FG_PROFILE");
static constexpr uint32_t BAUD = FG_PROFILE == 0 ? 115200 :
    FG_PROFILE == 1 ? 230400 : FG_PROFILE == 2 ? 460800 : 921600;
static constexpr size_t CHUNK = FG_PROFILE == 4 ? 384 : 192;
static constexpr size_t MAX_JPEG = 1500000;
static camera_fb_t *held = nullptr;
static uint32_t heldSeq = 0;
static uint32_t heldHash = 0;
static bool ready = false;
static char line[80];
static size_t lineLen = 0;

static uint32_t adler32(const uint8_t *p, size_t n) {
  uint32_t a = 1, b = 0;
  for (size_t i = 0; i < n; ++i) { a = (a + p[i]) % 65521U; b = (b + a) % 65521U; }
  return (b << 16) | a;
}

static bool validJpeg(const camera_fb_t *f) {
  return f && f->format == PIXFORMAT_JPEG && f->len >= 4 && f->len <= MAX_JPEG &&
         f->width == 1600 && f->height == 1200 &&
         f->buf[0] == 0xff && f->buf[1] == 0xd8 &&
         f->buf[f->len - 2] == 0xff && f->buf[f->len - 1] == 0xd9;
}

static void releasePhoto() {
  if (held) esp_camera_fb_return(held);
  held = nullptr;
  heldSeq = heldHash = 0;
}

static void sendReady() {
  Serial.printf("FG1 READY %lu %u %u %u %lu %lu\n",
                static_cast<unsigned long>(heldSeq), static_cast<unsigned>(held->len),
                static_cast<unsigned>(held->width), static_cast<unsigned>(held->height),
                static_cast<unsigned long>(millis()), static_cast<unsigned long>(heldHash));
  Serial.flush();
}

static void command(char *s) {
  unsigned long seq = 0, offset = 0, length = 0;
  if (strcmp(s, "FG1 INFO") == 0) {
    Serial.printf("FG1 INFO %lu %u %u %u\n",
                  static_cast<unsigned long>(BAUD), static_cast<unsigned>(CHUNK),
                  ready ? 1 : 0, static_cast<unsigned>(FG_PROFILE));
  } else if (strcmp(s, "FG1 PING") == 0) {
    Serial.printf("FG1 PONG %u %u\n", ready ? 1 : 0, held ? 1 : 0);
  } else if (sscanf(s, "FG1 CAP %lu", &seq) == 1 && strncmp(s, "FG1 CAP ", 8) == 0 && seq > 0) {
    if (!ready) { Serial.printf("FG1 ERR %lu CAMERA\n", seq); return; }
    if (held) {
      if (heldSeq == seq) sendReady();
      else Serial.printf("FG1 ERR %lu BUSY\n", seq);
      return;
    }
    camera_fb_t *f = esp_camera_fb_get();
    if (!validJpeg(f)) {
      if (f) esp_camera_fb_return(f);
      Serial.printf("FG1 ERR %lu JPEG\n", seq);
      return;
    }
    held = f;
    heldSeq = static_cast<uint32_t>(seq);
    heldHash = adler32(f->buf, f->len);
    sendReady();
  } else if (sscanf(s, "FG1 GET %lu %lu %lu", &seq, &offset, &length) == 3 &&
             strncmp(s, "FG1 GET ", 8) == 0) {
    if (!held || heldSeq != seq || length == 0 || length > CHUNK ||
        offset > held->len || length > held->len - offset) {
      Serial.printf("FG1 ERR %lu RANGE\n", seq); return;
    }
    const uint8_t *p = held->buf + offset;
    uint32_t sum = 0;
    for (size_t i = 0; i < length; ++i) sum = (sum + p[i]) & 0xffffU;
    Serial.printf("FG1 DATA %lu %lu %lu %lu\n", seq, offset, length, static_cast<unsigned long>(sum));
    Serial.write(p, length);
    Serial.flush();
  } else if (sscanf(s, "FG1 DONE %lu", &seq) == 1 && strncmp(s, "FG1 DONE ", 9) == 0) {
    if (held && heldSeq == seq) { releasePhoto(); Serial.printf("FG1 FREED %lu\n", seq); }
    else Serial.printf("FG1 ERR %lu NOFRAME\n", seq);
  } else if (sscanf(s, "FG1 ABORT %lu", &seq) == 1 && strncmp(s, "FG1 ABORT ", 10) == 0) {
    if (held && heldSeq == seq) { releasePhoto(); Serial.printf("FG1 FREED %lu\n", seq); }
    else Serial.printf("FG1 ERR %lu NOFRAME\n", seq);
  } else {
    Serial.println("FG1 ERR 0 COMMAND");
  }
}

void setup() {
  Serial.begin(BAUD);
  Serial.setDebugOutput(false);
  Serial.setTimeout(100);
  if (!psramFound()) return;
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM; c.pin_d1 = Y3_GPIO_NUM;
  c.pin_d2 = Y4_GPIO_NUM; c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM; c.pin_d5 = Y7_GPIO_NUM;
  c.pin_d6 = Y8_GPIO_NUM; c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM; c.pin_pclk = PCLK_GPIO_NUM;
  c.pin_vsync = VSYNC_GPIO_NUM; c.pin_href = HREF_GPIO_NUM;
  c.pin_sccb_sda = SIOD_GPIO_NUM; c.pin_sccb_scl = SIOC_GPIO_NUM;
  c.pin_pwdn = PWDN_GPIO_NUM; c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = 20000000;
  c.pixel_format = PIXFORMAT_JPEG;
  c.frame_size = FRAMESIZE_UXGA; // 1600 x 1200, no later QVGA override
  c.jpeg_quality = 10;          // lower number = better quality
  // Keep the most recent frames available. WHEN_EMPTY with one buffer can
  // return an old frame captured shortly after camera initialization.
  c.fb_count = 2;
  c.fb_location = CAMERA_FB_IN_PSRAM;
  c.grab_mode = CAMERA_GRAB_LATEST;
  if (esp_camera_init(&c) != ESP_OK) return;
  sensor_t *sensor = esp_camera_sensor_get();
  if (!sensor) return;
  // A phone-like exposure is not guaranteed by the sensor defaults. Enable
  // automatic exposure, gain and white balance; disable color effects.
  if (sensor->set_exposure_ctrl(sensor, 1) != 0 ||
      sensor->set_gain_ctrl(sensor, 1) != 0 ||
      sensor->set_whitebal(sensor, 1) != 0 ||
      sensor->set_awb_gain(sensor, 1) != 0 ||
      sensor->set_special_effect(sensor, 0) != 0) return;
  // Let the sensor converge before accepting the first capture command.
  for (int i = 0; i < 10; ++i) {
    camera_fb_t *warmup = esp_camera_fb_get();
    if (!warmup) return;
    esp_camera_fb_return(warmup);
  }
  ready = true;
}

void loop() {
  while (Serial.available()) {
    char ch = static_cast<char>(Serial.read());
    if (ch == '\n') {
      line[lineLen] = 0;
      if (lineLen) command(line);
      lineLen = 0;
    } else if (ch != '\r') {
      if (lineLen < sizeof(line) - 1) line[lineLen++] = ch;
      else lineLen = 0;
    }
  }
  delay(FG_PROFILE == 4 ? 1 : 2);
}

