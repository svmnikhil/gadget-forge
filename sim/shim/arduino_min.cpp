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
