# UX triage: the Desk Focus Timer, driven through the website

Written 2026-11-30 (evening, Toronto). The focus timer was driven as a user would, only through the GadgetForge
window on Nikhil's Mac: Create New, the binder, the orb, the project page and its buttons. Each problem is what a
user meets, why it is wrong, and what was done. Judged as Steve would: does the user get what they asked for
without doing our work?

The project: a desk focus timer. Low wedge, rechargeable 5 V pack, 830-point breadboard, grid walls, $40 budget.

## Blockers: the user could not go on without doing our work

| # | What the user met | Why | Fixed |
|---|---|---|---|
| 1 | The crew asked the user to run a git command, then type "go" | All designs share one git folder. A failed attempt's files stayed in it, and git refused to switch to the next job's branch. The crew cannot touch git, so it handed the job to the user. | `e4e487b`: a failed attempt is moved aside into the data folder; every branch switch first sets aside leftovers; every step works on its own job's branch. The crew may never ask a user to run a command. |
| 2 | After a rerun the crew said the brief now asks for solid walls and asked which the user wanted | A rerun of a failed first design was treated as a change to the last version; this project has no version, so it started from nothing and lost every choice. | `cae2461`: a project with no version has one first design. Restarting it reopens that same job with its choices and passed stages, and gives the stopped stage a fresh set of tries. |
| 3 | "Carry on" made the crew ask the user what carrying on meant | The button only sent a chat message. | `bce7332`: on a project with no version, Carry on reopens the stopped first design in code. |
| 4 | Pressing Carry on showed a raw database error | The carry-on was recorded with an action kind the real database refuses. The test database does not enforce the real one's rules, so every test passed. | `391dafd`: an allowed kind; the tests now check every write against the real database's rules. |
| 5 | After that error, the page offered no way forward at all | The "Stopped" card looked only at the newest job, which was the stray change. | `d077916`: a stopped first design always shows Carry on. |
| 6 | The body failed four times on "the top is 78% open" while the crew changed the grid and nothing moved | Our layout code stood the 95 x 45 x 25 mm battery pack on the end of the breadboard, as if it plugged in. The checks looked at it there; Archie drew a bay elsewhere and was never told. | `bce7332`: every power part (pack, AA and AAA holders, 5 V feed) hangs on its own leads and takes no place on the breadboard. |

| 6b | With every design stage passed, the page said "The forge is paused at Review" and waited for the user | The note that wakes Steve's fresh review session was handed to the designers' session, still at work, as if the user had typed it. It rightly refused to review its own work, and nothing was left to start Steve. | This commit: GadgetForge's own notes wait for the next session the runner starts; only what a person types reaches a running one. |

## Major: wrong or misleading, but the user could go on

| # | What the user met | Why | State |
|---|---|---|---|
| 7 | The home card showed a finished body for a design whose body never passed | Moving a part committed every changed file, including a failed body; the card did not check the body passed. | Fixed `dadcc0e`. |
| 8 | Editing after the first run hid everything behind the orb | The orb covered any job on a project with no version. | Fixed `9f95272`: only the first job. |
| 9 | "Firmware passed" although none of its three behaviour tests ran | The simulator could not turn a knob; a scenario it cannot run is listed as "not proven" while the stage still passes. It also runs a few seconds at most, so a timer's "time is up" can never be tested. | Knob and room light fixed (this commit): a scenario's knob or light is the voltage on the pin that reads it, as for sensors; tested with a compiled sketch. Still open: a stage that tested nothing should say "not tested", not "passed"; minutes-long behaviour cannot be simulated. |
| 10 | Grid walls failed on a 75% limit | The limit is a number I chose, not a standard. Archie's own skill aims at 20 to 60% open. | Open: Nikhil's call. |
| 11 | The Body card still reads "4 tries" after Carry on gave it fresh ones | The count shows every attempt ever made. | Open, minor. |

## Minor: wording, layout, consistency

| # | What the user met | State |
|---|---|---|
| 12 | Chat text ran off the right edge of a narrow window | Fixed `8e82bce`: long lines wrap. |
| 13 | The home card says "$63.05 total"; the project page says "$28.65 to buy" | Open: one figure, one label, everywhere. |
| 14 | The home card said "The crew is working on it" when nothing was running | Open: it means "a job is open". Say "Stopped" or "Waiting for you" when that is the truth. |
| 15 | Crew messages are long paragraphs in our words: gate, attempt, brief, layout, merge review | Open: covered by the progress trail proposal (stage names a user knows, one line each). |
| 16 | The conversation shows internal cards ("Change: discarded", "New idea: discarded") | Open: hide jobs the user never chose; the trail replaces them. |
| 18 | GadgetForge's own notes to the crew showed in the conversation with tool calls in them ("call forge_brief('6b0df…')"), and the Carry on note looked as if the user had typed it | Fixed in this commit: notes are grey lines in plain words; Carry on's note is marked as GadgetForge's. |
| 19 | The battery pack is drawn outside the body; Nikhil: "the battery pack is not aligned and placed inside the shell" | Fixed in this commit: Archie records a bay for every part on its own leads; the body check makes sure the part fits it, inside the body and empty; the viewer draws it there with its leads. His brief no longer reads as if the pack were on the breadboard. |
| 20 | Nikhil: "the screen is not aligned and placed inside the shell" | Open, and a data gap: the screen module was found during the forge without a drawing of where its glass sits, so its window is a guess and no check can line it up. The part reader must find the active area's offset on the module's drawing, or the forge should ask for a module whose drawing it has. Also: our module outline stops at its circuit board, while the part's record gives 11.3 mm overall, and the crew read the two differently. |
| 17 | The knob is a trimmer turned with a screwdriver | Open: the catalogue has no panel potentiometer with a shaft; Tesla had to take the trimmer and Archie must print a cap. |

## What this run says about GadgetForge

- **Failure was the user's problem.** Six blockers, each a place where our own fault surfaced as a question to the user. Every one was in code, not in the crew's judgement; the crew diagnosed two of them correctly from the outside.
- **Our tests were weaker than the real thing:** an in-memory database without the real rules, and no test of what happens after a failure. Both are now covered for what was found.
- **A "pass" must mean tested.** The firmware stage is the clearest case of a green tick over nothing.
