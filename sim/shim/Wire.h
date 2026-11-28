// Minimal Wire (I2C master, write only) for the avr-gcc shim. The real library is used with arduino-cli.
#ifndef GF_WIRE_H
#define GF_WIRE_H
#include <stdint.h>
#include <stddef.h>
class TwoWire {
 public:
  void begin();
  void setClock(unsigned long hz);
  void beginTransmission(uint8_t address);
  size_t write(uint8_t value);
  size_t write(const uint8_t* data, size_t n);
  uint8_t endTransmission(bool sendStop = true);
 private:
  uint8_t addr_, len_, buf_[32];
};
extern TwoWire Wire;
#endif
