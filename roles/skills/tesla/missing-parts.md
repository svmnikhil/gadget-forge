---
name: missing-parts
applies_when: always
at: numbers, wiring
---
## When the catalogue lacks a part

Do not stop and do not make do. Call forge_need_part: say what the part is and what it must do, in numbers (supply
voltage, size, range, resolution). Size matters: on a small breadboard ask for the small version of a module, and
say the largest it may be. A real part with a datasheet is found and added to bench_parts; read its
datasheet_constraints like any other part's, then design with it.
