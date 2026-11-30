---
name: sound
applies_when: has_sound
at: numbers, wiring
---
## Sound

- A buzzer is as loud as its datasheet says only at its rated voltage. Work out the voltage it actually gets: a
  series resistor in front of a 5 V buzzer leaves it 3 V and quiet. If its current is within what a pin gives,
  drive it from the pin with no resistor; if not, switch it with a transistor from the 5 V rail.
- An active buzzer sounds on a steady level; a passive one needs a tone on a PWM pin. Say which in the pin's mode.
- Give the pin that drives it `reads`: `sound`, so the scenarios' beeps are checked on it.
