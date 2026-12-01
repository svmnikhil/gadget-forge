---
name: inputs
applies_when: has_press or has_knob or has_sensor
at: wiring
---
## Inputs

- Never leave an input floating: use the internal pull-up with a button to ground, or a divider.
- Give each button's pin `reads`: the name the scenarios press it by.
- A light or position sensor is read as a voltage divider into an ADC pin.
- A sensor with an analogue output goes to a pin that can read one (mode adc). Give that pin `reads`: the sense
  name the scenarios use for it, so the check knows which pin to drive.
- A knob is read like a sensor: its wiper goes to an analogue pin in mode adc with `reads`: `knob`, and a light
  sensor's pin reads `light`, so the scenarios that turn the knob or change the room's light drive that pin.
