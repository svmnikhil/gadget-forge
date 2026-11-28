// Minimal Arduino-compatible core for compiling simple sketches with plain avr-gcc
// (used when arduino-cli is not installed; covers what V1 firmware uses and nothing more).
#include <avr/io.h>
#include <avr/interrupt.h>
#include <stdint.h>

#define INPUT 0
#define OUTPUT 1
#define INPUT_PULLUP 2
#define LOW 0
#define HIGH 1
typedef bool boolean;

static volatile uint32_t _ms;
ISR(TIMER0_COMPA_vect) { _ms++; }

unsigned long millis() { cli(); uint32_t m = _ms; sei(); return m; }

static volatile uint8_t* _ddr(uint8_t p)  { return p <= 7 ? &DDRD  : &DDRB;  }
static volatile uint8_t* _port(uint8_t p) { return p <= 7 ? &PORTD : &PORTB; }
static volatile uint8_t* _pin(uint8_t p)  { return p <= 7 ? &PIND  : &PINB;  }
static uint8_t _bit(uint8_t p) { return p <= 7 ? (1 << p) : (1 << (p - 8)); }

void pinMode(uint8_t p, uint8_t mode) {
  if (mode == OUTPUT) *_ddr(p) |= _bit(p);
  else { *_ddr(p) &= ~_bit(p); if (mode == INPUT_PULLUP) *_port(p) |= _bit(p); else *_port(p) &= ~_bit(p); }
}
void digitalWrite(uint8_t p, uint8_t v) { if (v) *_port(p) |= _bit(p); else *_port(p) &= ~_bit(p); }
int digitalRead(uint8_t p) { return (*_pin(p) & _bit(p)) ? HIGH : LOW; }
void delay(unsigned long ms) { unsigned long t0 = millis(); while (millis() - t0 < ms) {} }

// analogRead: Arduino pin numbers A0..A5 are 14..19; a bare 0..5 is taken as the channel, as the real core does
int analogRead(uint8_t p) {
  uint8_t ch = p >= 14 ? p - 14 : p;
  ADMUX = (1 << REFS0) | (ch & 0x07);                     // AVcc reference
  ADCSRA = (1 << ADEN) | (1 << ADSC) | 7;                 // enable, start, clock / 128
  while (ADCSRA & (1 << ADSC)) {}
  return ADC;
}

#include "Wire.h"
static void _twi_wait() { while (!(TWCR & (1 << TWINT))) {} }
void TwoWire::begin() { TWSR = 0; TWBR = 72; TWCR = (1 << TWEN); len_ = 0; }          // 100 kHz at 16 MHz
void TwoWire::setClock(unsigned long hz) { TWBR = (uint8_t)(((16000000UL / hz) - 16) / 2); }
void TwoWire::beginTransmission(uint8_t address) { addr_ = address; len_ = 0; }
size_t TwoWire::write(uint8_t value) { if (len_ >= sizeof(buf_)) return 0; buf_[len_++] = value; return 1; }
size_t TwoWire::write(const uint8_t* data, size_t n) { size_t k = 0; while (k < n && write(data[k])) k++; return k; }
uint8_t TwoWire::endTransmission(bool sendStop) {
  TWCR = (1 << TWINT) | (1 << TWSTA) | (1 << TWEN); _twi_wait();
  TWDR = addr_ << 1; TWCR = (1 << TWINT) | (1 << TWEN); _twi_wait();
  for (uint8_t i = 0; i < len_; i++) { TWDR = buf_[i]; TWCR = (1 << TWINT) | (1 << TWEN); _twi_wait(); }
  if (sendStop) TWCR = (1 << TWINT) | (1 << TWSTO) | (1 << TWEN);
  len_ = 0;
  return 0;
}
TwoWire Wire;

void setup();
void loop();

int main() {
  // timer0 CTC at 1 kHz for millis()
  TCCR0A = (1 << WGM01);
  TCCR0B = (1 << CS01) | (1 << CS00);   // /64
  OCR0A = 249;                          // 16 MHz / 64 / 250 = 1 kHz
  TIMSK0 = (1 << OCIE0A);
  sei();
  setup();
  for (;;) loop();
}
