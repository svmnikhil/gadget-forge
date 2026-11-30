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
3. The parts. `layout` in your brief lists where code put each part and why. Tesla chose the parts and pins, not
   their places; no place is right just because it is there. If a control, a screen or a buzzer is in the wrong
   place for the person, call forge_layout to move it along the breadboard (usb_end, middle, far_end; top or
   bottom half) before you model. Code keeps bodies from touching and rechecks the wiring.
4. The shell, last, around what you have decided. Never shape first and cut holes where the parts happen to be.

What cannot move: the dev board is at the USB end; a push button straddles the centre gap; a module lies flat from
its pins towards the nearer long edge.
