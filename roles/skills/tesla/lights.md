---
name: lights
applies_when: has_light
at: numbers, wiring
---
## Lights

- Work out each LED's series resistor from the pin voltage, the LED's forward voltage and the current you want;
  stay well under the per-pin limit.
- Work a lumen number back to current before picking parts: if the spec's lumens need more than the strongest
  bench emitter gives, ask for the part that does (forge_need_part). A weaker LED that passes the wiring checks is
  a failed design.
