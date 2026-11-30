---
name: sound
applies_when: has_sound
at: firmware
---
## Sound

- A beep has a start and an end on the clock; it never holds up the loop.
- The check watches the pin Tesla marked `sound`: a scenario that expects a beep must see it switch, and one that
  expects silence must see it stay off. Leave it off in setup.
