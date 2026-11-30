---
name: how-it-is-used
applies_when: always
at: spec
---
## How it is held and used

The use context is what the layout and the body are designed from. Make it exact enough to design a grip from.

- Say how the person holds or faces it: in two hands like a game controller, in one hand like a remote, standing on
  a desk in front of them, on a shelf across the room.
- Say which hand or finger works each control, and which control is used most.
- Name buttons by what they mean, and use those names in the scenarios (`press`): `up`, `down`, `left`, `right`
  for directions, otherwise a plain word (`start`, `mode`). The body is checked against these names: 'up' must not
  end up below 'down'.
- Say where the eyes are while the hands are busy, so nothing a hand does covers what the person is looking at.
- Put the same facts in `use`, where code reads them: the grip (two_hands, one_hand, or none when it stands and a
  finger comes to it), and for each control its name, the digit that works it, and how often. The layout is
  searched against exactly this, and the finished body is measured against it.
