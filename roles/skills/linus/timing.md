---
name: timing
applies_when: always
at: firmware
---
## Time

Do not block. Time things with the clock, not with long delays, so an input is never missed while an output is
busy. Keep one loop that reads the inputs, updates the state and writes the outputs, each pass.
