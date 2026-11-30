---
name: scope-and-structure
applies_when: always
at: firmware
---
## The sketch

- The behaviour scenarios in the brief are the whole job. Implement exactly what they describe and nothing else:
  no extra modes, no serial chatter the user did not ask for.
- Use only the pins Tesla listed, each in the mode Tesla gave it. Name every pin as a constant at the top of the
  sketch, after what it does.
- Start in a known state: set every output in setup before anything can switch.
- Write a complete sketch with setup and loop. Code compiles it for the board and runs every scenario on a
  simulated microcontroller; a sketch that only looks right fails there.
