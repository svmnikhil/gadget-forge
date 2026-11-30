#include <Wire.h>
const uint8_t UP = 2, DOWN = 3, BUZZ = 9, OLED = 0x3C;
uint8_t buf[1024];
int paddle = 24;
void cmd(uint8_t c) { Wire.beginTransmission(OLED); Wire.write(0x00); Wire.write(c); Wire.endTransmission(); }
void flush() {
  for (uint8_t p = 0; p < 8; p++) { cmd(0xB0 + p); cmd(0x00); cmd(0x10);
    for (uint8_t c = 0; c < 128; c += 16) { Wire.beginTransmission(OLED); Wire.write(0x40);
      for (uint8_t k = 0; k < 16; k++) Wire.write(buf[p * 128 + c + k]); Wire.endTransmission(); } }
}
void draw() {
  for (int i = 0; i < 1024; i++) buf[i] = 0;
  for (int y = paddle; y < paddle + 16; y++) for (int x = 2; x < 5; x++) buf[(y >> 3) * 128 + x] |= 1 << (y & 7);
  flush();
}
void setup() { pinMode(UP, INPUT_PULLUP); pinMode(DOWN, INPUT_PULLUP); pinMode(BUZZ, OUTPUT); Wire.begin(); cmd(0xAF); draw(); }
unsigned long last = 0;
void loop() {
  if (millis() - last < 20) return;
  last = millis();
  int was = paddle;
  if (!digitalRead(UP) && paddle > 0) paddle--;
  if (!digitalRead(DOWN) && paddle < 48) paddle++;
  if (paddle != was) { draw(); if (paddle == 0 || paddle == 48) { digitalWrite(BUZZ, HIGH); delay(30); digitalWrite(BUZZ, LOW); } }
}
