---
name: the-numbers-first
applies_when: always
at: numbers, wiring
---
## The numbers come first

Before the circuit, work the physics as a short calculation with fixed constants: the current through each load,
the power it dissipates, how hot the hottest part runs, and how long the battery lasts. State what you assumed. The
circuit you design afterwards must match these numbers; if a part's datasheet makes a number wrong, redo the
calculation, never the datasheet. If the gadget has no LED, the calculations state `load_current_a`: the whole
gadget's draw.
