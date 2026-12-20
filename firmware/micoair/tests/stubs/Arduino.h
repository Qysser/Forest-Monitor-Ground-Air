#pragma once
#include <cstdint>
#include <cstddef>
#include <cstdio>
#include <cstdarg>
#include <string>
struct MockSerial {
  std::string out;
  void begin(uint32_t) {}
  void setDebugOutput(bool) {}
  void setTimeout(int) {}
  void flush() {}
  int available() { return 0; }
  int read() { return -1; }
  void printf(const char *fmt,...) {
    char buf[256]; va_list ap; va_start(ap,fmt);
    int n=vsnprintf(buf,sizeof buf,fmt,ap); va_end(ap);
    if(n>0 && n<(int)sizeof buf) out.append(buf,n);
  }
  size_t write(const uint8_t *p,size_t n) { out.append((const char*)p,n); return n; }
  void println(const char *s) { out+=s; out+='\n'; }
};
extern MockSerial Serial;
inline unsigned long millis(){ return 100; }
inline bool psramFound(){ return true; }
inline void delay(int){}
