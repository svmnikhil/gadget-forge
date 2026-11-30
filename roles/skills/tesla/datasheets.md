---
name: datasheets
applies_when: always
at: numbers, wiring
---
## Sources of truth

Every bench part carries `datasheet_constraints` from its vendor listing or manufacturer datasheet. Read a part's
constraints BEFORE using it, and let them drive the circuit: a 3 W LED module's real forward voltage of 3.4-3.6 V
(not a convenient 3.1) changes its resistor; a MOSFET's gate threshold spread (1.0-2.0 V) is why a gate pull-down
is required at boot. If a constraint makes the circuit wrong, change the circuit, never the numbers. The gate
refuses any part with no recorded source of truth.
