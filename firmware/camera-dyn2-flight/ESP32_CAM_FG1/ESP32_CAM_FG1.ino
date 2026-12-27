#include <Arduino.h>
#include <esp_camera.h>
#include <cstring>
#include "board_config.h"

// FG1 UART bench candidate; one retained camera frame, checked chunks.
// UART0: GPIO3 RX <- MicoAir TX4, GPIO1 TX -> MicoAir RX4, common GND.
// No Wi-Fi, timers, or debug output on the binary image channel.
// DYN2 bench protocol: CFG locks chunk and resolution per sequence.
static constexpr uint32_t BAUD = 230400;
static constexpr size_t DEFAULT_CHUNK = 192;
static constexpr unsigned PROFILE_ID = 1;
static uint32_t configuredSeq = 0;
static size_t configuredChunk = DEFAULT_CHUNK;
struct FrameMode { framesize_t size; uint16_t width, height; };
static constexpr FrameMode MODES[] = {
  {FRAMESIZE_UXGA,1600,1200}, {FRAMESIZE_SXGA,1280,1024},
  {FRAMESIZE_HD,1280,720}, {FRAMESIZE_XGA,1024,768},
  {FRAMESIZE_SVGA,800,600}, {FRAMESIZE_VGA,640,480},
  {FRAMESIZE_QVGA,320,240}
};
static constexpr size_t MODE_COUNT = sizeof(MODES) / sizeof(MODES[0]);
static unsigned configuredResolution = 0;
static int appliedResolution = 0;
static bool discardAfterSwitch = false;
static bool validChunk(unsigned long n) {
  return n == 192 || n == 256 || n == 384 || n == 512;
}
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

// Verify actual encoded JPEG dimensions, not only camera driver metadata.
static bool jpegDimensionsMatch(const uint8_t *p, size_t n, unsigned w, unsigned h) {
  size_t i = 2;
  while (i + 1 < n) {
    if (p[i++] != 0xff) return false;
    while (i < n && p[i] == 0xff) ++i;
    if (i >= n) return false;
    const uint8_t marker = p[i++];
    if (marker == 0xda || marker == 0xd9 || marker == 0x00) return false;
    if (marker == 0x01 || (marker >= 0xd0 && marker <= 0xd7)) continue;
    if (i + 2 > n) return false;
    const size_t len = (static_cast<size_t>(p[i]) << 8) | p[i+1];
    if (len < 2 || len > n - i) return false;
    const bool sof = marker >= 0xc0 && marker <= 0xcf &&
                     marker != 0xc4 && marker != 0xc8 && marker != 0xcc;
    if (sof) {
      if (len < 8) return false;
      const unsigned actualH = (static_cast<unsigned>(p[i+3]) << 8) | p[i+4];
      const unsigned actualW = (static_cast<unsigned>(p[i+5]) << 8) | p[i+6];
      return actualW == w && actualH == h;
    }
    i += len;
  }
  return false;
}
static bool validJpeg(const camera_fb_t *f) {
  const auto &m = MODES[configuredResolution];
  return f && f->buf && f->format == PIXFORMAT_JPEG &&
         f->len >= 4 && f->len <= MAX_JPEG &&
         f->width == m.width && f->height == m.height &&
         f->buf[0] == 0xff && f->buf[1] == 0xd8 &&
         f->buf[f->len - 2] == 0xff && f->buf[f->len - 1] == 0xd9 &&
         jpegDimensionsMatch(f->buf, f->len, m.width, m.height);
}

static void releasePhoto() {
  if (held) esp_camera_fb_return(held);
  held = nullptr;
  heldSeq = heldHash = 0;
  configuredSeq = 0;
  configuredChunk = DEFAULT_CHUNK;
  configuredResolution = 0;
}

static void sendReady() {
  Serial.printf("FG1 READY %lu %u %u %u %lu %lu %u %u\n",
                static_cast<unsigned long>(heldSeq), static_cast<unsigned>(held->len),
                static_cast<unsigned>(held->width), static_cast<unsigned>(held->height),
                static_cast<unsigned long>(millis()), static_cast<unsigned long>(heldHash), static_cast<unsigned>(configuredChunk), configuredResolution);
  Serial.flush();
}

static void command(char *s) {
  unsigned long seq = 0, offset = 0, length = 0, resolutionId = 0;
  char extra = 0;
  if (strcmp(s, "FG1 INFO") == 0) {
    Serial.printf("FG1 INFO %lu %u %u %u DYN2\n",
                  static_cast<unsigned long>(BAUD), static_cast<unsigned>(DEFAULT_CHUNK),
                  ready ? 1 : 0, static_cast<unsigned>(PROFILE_ID));
  } else if (strcmp(s, "FG1 PING") == 0) {
    Serial.printf("FG1 PONG %u %u\n", ready ? 1 : 0, held ? 1 : 0);
  } else if (sscanf(s, "FG1 CFG %lu %lu %lu %c", &seq, &length, &resolutionId, &extra) == 3 &&
             strncmp(s, "FG1 CFG ", 8) == 0 && seq > 0 && seq <= 999999) {
    if (!ready) { Serial.printf("FG1 ERR %lu CAMERA\n", seq); return; }
    if (!validChunk(length)) { Serial.printf("FG1 ERR %lu CHUNK\n", seq); return; }
    if (resolutionId >= MODE_COUNT) { Serial.printf("FG1 ERR %lu RESOLUTION\n", seq); return; }
    // A retained frame cannot change size or resolution until released.
    if (held && (heldSeq != seq || configuredChunk != length ||
                 configuredResolution != resolutionId)) {
      Serial.printf("FG1 ERR %lu BUSY\n", seq); return;
    }
    if (!held && appliedResolution != static_cast<int>(resolutionId)) {
      configuredSeq = 0; // no capture permitted after a failed switch
      sensor_t *sensor = esp_camera_sensor_get();
      if (!sensor || sensor->set_framesize(sensor, MODES[resolutionId].size) != 0) {
        appliedResolution = -1;
        Serial.printf("FG1 ERR %lu RESOLUTION\n", seq); return;
      }
      appliedResolution = static_cast<int>(resolutionId);
      discardAfterSwitch = true;
    }
    configuredSeq = static_cast<uint32_t>(seq);
    configuredChunk = static_cast<size_t>(length);
    configuredResolution = static_cast<unsigned>(resolutionId);
    Serial.printf("FG1 CFGOK %lu %u %u\n", seq,
                  static_cast<unsigned>(configuredChunk), configuredResolution);
  } else if (sscanf(s, "FG1 CAP %lu %c", &seq, &extra) == 1 &&
             strncmp(s, "FG1 CAP ", 8) == 0 && seq > 0) {
    if (configuredSeq != seq) { Serial.printf("FG1 ERR %lu CONFIG\n", seq); return; }
    if (!ready) { Serial.printf("FG1 ERR %lu CAMERA\n", seq); return; }
    if (held) {
      if (heldSeq == seq) sendReady();
      else Serial.printf("FG1 ERR %lu BUSY\n", seq);
      return;
    }
    camera_fb_t *f = nullptr;
    // The latest-frame queue may still contain images from the old setting.
    // Discard one matching transitional frame after switching, then verify SOF.
    const uint32_t start = millis();
    for (unsigned attempt = 0; attempt < 5; ++attempt) {
      if (attempt > 0 && static_cast<uint32_t>(millis() - start) >= 3000U) break;
      f = esp_camera_fb_get();
      if (!f) break;
      if (validJpeg(f)) {
        if (!discardAfterSwitch) break;
        discardAfterSwitch = false;
      }
      esp_camera_fb_return(f);
      f = nullptr;
    }
    if (!f) { Serial.printf("FG1 ERR %lu JPEG\n", seq); return; }
    held = f;
    heldSeq = static_cast<uint32_t>(seq);
    heldHash = adler32(f->buf, f->len);
    sendReady();
  } else if (sscanf(s, "FG1 GET %lu %lu %lu", &seq, &offset, &length) == 3 &&
             strncmp(s, "FG1 GET ", 8) == 0) {
    if (!held || heldSeq != seq || length == 0 || length > configuredChunk ||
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
  c.frame_size = FRAMESIZE_UXGA; // allocate buffers for largest supported mode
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
  appliedResolution = 0;
  discardAfterSwitch = false;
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
  delay(2);
}

