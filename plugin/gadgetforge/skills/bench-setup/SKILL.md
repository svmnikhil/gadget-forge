---
name: bench-setup
description: >
  Set up or review the user's Gadget Forge bench: which dev board, breadboard and 3D printer they have. Use when
  the user says "set up my bench", "I got a new board / breadboard / printer", or is new to Gadget Forge.
---

# Bench setup

1. Call `forge_bench` to see what is chosen and what the choices are.
2. Ask the user for anything missing: dev board, breadboard, 3D printer. Offer the listed options.
3. Call `forge_set_bench` with the ids.
4. Confirm the saved choice to the user and give the bench page link (`bench_page`), where they can review or
   change it later.
