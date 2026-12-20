#pragma once
#include <cstdint>
#include <cstddef>
#define PIXFORMAT_JPEG 1
#define LEDC_CHANNEL_0 0
#define LEDC_TIMER_0 0
#define FRAMESIZE_UXGA 13
#define CAMERA_FB_IN_PSRAM 1
#define CAMERA_GRAB_LATEST 1
#define ESP_OK 0
struct camera_fb_t {uint8_t *buf; size_t len; size_t width,height; int format;};
struct camera_config_t {
 int ledc_channel,ledc_timer,pin_d0,pin_d1,pin_d2,pin_d3,pin_d4,pin_d5,pin_d6,pin_d7;
 int pin_xclk,pin_pclk,pin_vsync,pin_href,pin_sccb_sda,pin_sccb_scl,pin_pwdn,pin_reset;
 int xclk_freq_hz,pixel_format,frame_size,jpeg_quality,fb_count,fb_location,grab_mode;
};
struct sensor_t {
 int (*set_exposure_ctrl)(sensor_t*,int),(*set_gain_ctrl)(sensor_t*,int),
     (*set_whitebal)(sensor_t*,int),(*set_awb_gain)(sensor_t*,int),(*set_special_effect)(sensor_t*,int);
};
camera_fb_t *esp_camera_fb_get();
void esp_camera_fb_return(camera_fb_t*);
inline int esp_camera_init(camera_config_t*){return ESP_OK;}
inline sensor_t *esp_camera_sensor_get(){return nullptr;}
