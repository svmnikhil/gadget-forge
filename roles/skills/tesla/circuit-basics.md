---
name: circuit-basics
applies_when: always
at: wiring
---
## Before first power

- Choose the fewest parts that do the job. The dev board already has a regulator, a clock and USB.
- Every part the goal spec asks for by name is in the design. If the spec asks for a fuse and yours has none, the
  design is wrong, whatever the checks say.
- Give every signal a pin that can do what you ask of it (PWM for dimming, ADC for an analogue reading).
- Keep 5 V and ground as their own nets and name the other nets after what they carry.
- Write bring-up steps a person can follow with a multimeter: what to measure and what to expect.
