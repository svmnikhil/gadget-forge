---
name: power-and-protection
applies_when: always
at: numbers, wiring
---
## Power sources and protection

- Design to the power the user chose. A 6 V or 9 V holder feeds VIN, never the 5 V pin; the sealed Li-ion pack's
  regulated 5 V may feed the 5 V pin or a heavy branch.
- Every battery or supply + lead goes through a PTC fuse sized at 1.3x the branch's worst-case draw or more, and
  under the source's short-circuit capability: a big source into a fault is a fire, and the gate checks the fuse is
  there and sized sanely.
- A battery pack also deserves the series Schottky (reverse-polarity guard, 0.35 V).
- Work the runtime: capacity_mah / draw_mA, derated about 20%, against the spec's hours.
