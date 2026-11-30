---
name: layout-before-shape
applies_when: always
at: body
---
## Lay it out before you shape it

A product is designed from the outside in: first the person, then where each thing they meet must be, then the
parts under those places, then the shell. Work in that order.

1. The person. Read the goal spec's use context and the user's choices: held or standing, which hand is where,
   which way is up for them, where their eyes are.
2. The seat. Choose which way the breadboard lies in the product. This one decision turns every part at once: it
   sets which end the cable leaves from, which way a screen reads, and whether two buttons sit side by side or one
   above the other.
3. The parts. `layout` in your brief gives the search's best arrangements: for each, which way the breadboard
   lies, what moved, and what is still wrong with it (a stretch for a thumb, a screen on its side, a cable into a
   hand). None is right just because it scored best: the search knows hands and eyes, not what looks and feels
   like this product. Weigh them as a designer, pick one or better it, and call forge_layout for any part you
   move (usb_end, middle, far_end; top or bottom half) before you model. Say in your rationale which trade you made.
4. The shell, last, around what you have decided. Never shape first and cut holes where the parts happen to be.

What cannot move: the dev board is at the USB end; a push button straddles the centre gap; a module lies flat from
its pins towards the nearer long edge.
