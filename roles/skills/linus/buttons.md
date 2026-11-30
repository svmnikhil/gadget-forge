---
name: buttons
applies_when: has_press
at: firmware
---
## Buttons

- A real button bounces. The check presses a simulated button with 4 ms of contact bounce and holds it down: one
  press must count once, and a held press must not repeat unless the scenario says holding repeats.
- A button held to move something (a paddle, a cursor) is read as a level on every pass, after debouncing; a
  button that switches something is read as an edge.
