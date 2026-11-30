---
name: sensors
applies_when: has_sensor or has_knob
at: firmware
---
## Readings

- A sensor reading arrives on the analogue pin Tesla marked as reading it. The check sets that pin to each
  scenario's reading, as that fraction of 5 V, and runs your sketch.
- Decide thresholds from the scenarios' numbers, with a small gap between switching on and switching off so a
  reading at the edge does not flicker.
