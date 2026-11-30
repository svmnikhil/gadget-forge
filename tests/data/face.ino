#include <Wire.h>
const uint8_t MOISTURE_PIN = A0;
const uint8_t OLED_ADDR = 0x3C;
const int DRY_RAW = 560, WET_RAW = 265;
uint8_t buf[1024];
void oledCmd(uint8_t c) { Wire.beginTransmission(OLED_ADDR); Wire.write(0x00); Wire.write(c); Wire.endTransmission(); }
void oledFlush() {
  for (uint8_t page = 0; page < 8; page++) {
    oledCmd(0xB0 + page); oledCmd(0x02); oledCmd(0x10);
    for (uint8_t col = 0; col < 128; col += 16) {
      Wire.beginTransmission(OLED_ADDR); Wire.write(0x40);
      for (uint8_t k = 0; k < 16; k++) Wire.write(buf[page * 128 + col + k]);
      Wire.endTransmission();
    }
  }
}
void px(int x, int y) { if (x < 0 || x > 127 || y < 0 || y > 63) return; buf[(y >> 3) * 128 + x] |= (1 << (y & 7)); }
void rect(int x0, int y0, int w, int h) { for (int y = y0; y < y0 + h; y++) for (int x = x0; x < x0 + w; x++) px(x, y); }
void face(uint8_t mood) {
  for (int i = 0; i < 1024; i++) buf[i] = 0;
  rect(30, 12, 12, 12); rect(86, 12, 12, 12);
  if (mood == 0) { rect(40, 50, 48, 4); rect(36, 54, 4, 6); rect(88, 54, 4, 6); }
  else if (mood == 1) { rect(40, 48, 48, 4); }
  else { rect(40, 52, 48, 4); rect(36, 44, 4, 8); rect(88, 44, 4, 8); }
  oledFlush();
}
uint8_t mood = 9;
void setup() { pinMode(MOISTURE_PIN, INPUT); Wire.begin(); oledCmd(0xAE); oledCmd(0xAF); }
void loop() {
  long raw = analogRead(MOISTURE_PIN);
  float m = (DRY_RAW - raw) / (float)(DRY_RAW - WET_RAW);
  uint8_t want = m < 0.30 ? 0 : (m > 0.70 ? 2 : 1);
  if (want != mood) { mood = want; face(mood); }
  delay(200);
}
