---
name: bench-setup
description: >
  Set up or review the user's Gadget Forge bench: which dev board, breadboard and 3D printer they have, and which
  reusable tray pieces to print. Use when the user says "set up my bench", "which tray pieces should I print",
  "I got a new board / breadboard / printer", or is new to Gadget Forge.
---

# Bench setup

1. Call `forge_bench` to see what is chosen and what the choices are.
2. Ask the user for anything missing: dev board, breadboard, 3D printer. Offer the listed options.
3. Call `forge_set_bench` with the ids.
4. Tell the user which tray pieces to print (`tray_pieces_to_print`), relay any note it carries (for example that
   a board with pins underneath plugs into the breadboard and needs no tray of its own), and give the bench page
   link, where each piece can be viewed in 3D and downloaded as STL or STEP.
5. Printing advice comes from the library itself: flat on the underside, no supports. The fit of the dovetails
   and hinge has not been confirmed by a test print yet, so suggest printing the smallest piece first.
