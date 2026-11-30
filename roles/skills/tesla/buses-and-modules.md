---
name: buses-and-modules
applies_when: has_display or has_sensor
at: wiring
---
## Modules on a bus

- An I2C part goes on the board's two bus pins, marked `bus` sda and scl in the brief, in mode i2c.
- Connect every pin of a module that its datasheet says must be connected (reset, chip select, address).
- A module's supply voltage and its logic level both come from its datasheet; do not assume 5 V.
