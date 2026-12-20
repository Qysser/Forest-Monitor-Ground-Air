#include <cassert>
#include <vector>
#include <cstring>
#include <Arduino.h>
#include <esp_camera.h>
MockSerial Serial;
static unsigned acquired=0, returned=0;
static std::vector<uint8_t> data(1000,7);
static camera_fb_t frame{data.data(),data.size(),1600,1200,PIXFORMAT_JPEG};
camera_fb_t *esp_camera_fb_get(){++acquired;return &frame;}
void esp_camera_fb_return(camera_fb_t* f){assert(f==&frame);++returned;}
#include "../ESP32_CAM_FG1/ESP32_CAM_FG1.ino"
static std::string cmd(const char *s){Serial.out.clear();char buf[80];std::strcpy(buf,s);command(buf);return Serial.out;}
int main(){
 data[0]=255;data[1]=216;data[data.size()-2]=255;data.back()=217;
 ready=true;
 char expected[80];std::snprintf(expected,sizeof expected,"FG1 INFO %lu %u 1 %u\n",(unsigned long)BAUD,(unsigned)CHUNK,(unsigned)FG_PROFILE);
 assert(cmd("FG1 INFO")==expected);
 assert(cmd("FG1 CAP 9").find("FG1 READY 9 1000 1600 1200")==0);
 assert(cmd("FG1 CAP 9").find("FG1 READY")==0 && acquired==1);
 assert(cmd("FG1 CAP 10")=="FG1 ERR 10 BUSY\n");
 char req[80];std::snprintf(req,sizeof req,"FG1 GET 9 0 %u",(unsigned)CHUNK);
 auto response=cmd(req); auto pos=response.find('\n');
 assert(pos!=std::string::npos && response.size()-pos-1==CHUNK);
 assert(std::memcmp(response.data()+pos+1,data.data(),CHUNK)==0);
 std::snprintf(req,sizeof req,"FG1 GET 9 0 %u",(unsigned)CHUNK+1);
 assert(cmd(req)=="FG1 ERR 9 RANGE\n");
 assert(cmd("FG1 GET 9 999 2")=="FG1 ERR 9 RANGE\n");
 assert(cmd("FG1 DONE 9")=="FG1 FREED 9\n" && returned==1);
 assert(cmd("FG1 DONE 9")=="FG1 ERR 9 NOFRAME\n");
 assert(cmd("FG1 CAP 10").find("FG1 READY")==0);
 assert(cmd("FG1 ABORT 10")=="FG1 FREED 10\n" && returned==2);
 frame.width=800;
 assert(cmd("FG1 CAP 11")=="FG1 ERR 11 JPEG\n" && returned==3);
}
