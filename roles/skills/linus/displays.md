---
name: displays
applies_when: has_display
at: firmware
---
## Displays

- A display is driven through the Wire library on the I2C pins. The check records every byte you send it: the
  display must be written to, and two scenarios that expect different things on it must not send it the same bytes.
- Redraw when what you show changes, not on every pass of the loop.
- The board has 2 KB of memory. A full frame buffer for a 128 x 64 screen takes half of it; draw in pages or keep
  the buffer the only large thing in the sketch.
