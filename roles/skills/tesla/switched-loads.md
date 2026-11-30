---
name: switched-loads
applies_when: has_light or has_sound
at: numbers, wiring
---
## Loads a pin cannot drive (over about 20 mA)

A GPIO pin gives 20 mA; the board's USB rail gives 400 mA and feeds the MCU. Anything heavier is switched, never
driven: the load runs from its own 5 V feed (psu-5v-2a) through its current limit (res-power-5w at these currents:
work out I squared R and respect the 5 W rating), into the MOSFET's drain; source to GND, gate to a GPIO pin. The
feed's ground must join the board's GND net or the gate voltage means nothing.
