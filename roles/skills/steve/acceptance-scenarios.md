---
name: acceptance-scenarios
applies_when: always
at: spec
---
## Acceptance scenarios

- A scenario is a situation and what the gadget must then do. The situation is a button state, a named button
  held (`press`), the room's light, a knob position, or any other sensor's reading by a name you choose (`sense`,
  from 0.0 at the bottom of its range to 1.0 at the top).
- What it must do is the light on or off (`expect_led`), what a display shows in a few words (`expect_show`), a
  beep or silence (`expect_sound`), or several of these.
- At least two scenarios must expect different things, or nothing has been specified.
- If the gadget makes a sound, at least one scenario expects it and one expects silence; a sound nobody tested is
  not specified.
- A knob is set with `knob` (0.0 fully down to 1.0 fully up) and the room's light with `light`; both are tested in
  simulation. A scenario runs for a few seconds of simulated time at most, so something that happens after
  minutes (a timer running out) cannot be tested there: give it a scenario anyway and expect it to be marked not
  proven.
