#include <Wire.h>
// an SSD1306 sketch that sends every command byte in its own transmission and fills the screen in horizontal mode
const uint8_t A = 0x3C;
void cmd(uint8_t c) { Wire.beginTransmission(A); Wire.write(0x00); Wire.write(c); Wire.endTransmission(); }
void setup() {
  Wire.begin();
  cmd(0xAE); cmd(0x20); cmd(0x00); cmd(0x21); cmd(0); cmd(127); cmd(0x22); cmd(0); cmd(7); cmd(0xAF);
  for (int i = 0; i < 1024; i += 16) {
    Wire.beginTransmission(A); Wire.write(0x40);
    for (int k = 0; k < 16; k++) Wire.write((i + k) / 128 == 7 ? 0xFF : 0x00);   // only the bottom page lit
    Wire.endTransmission();
  }
}
void loop() {}
