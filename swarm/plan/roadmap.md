# Roadmap for the swarm

Written 2026-11-24 from the director's plan. The Conductor reads this on a planning turn and hands back
the next few requests. Work top to bottom. A step is done when its exit is true on the branch the main
checkout is on, not when someone says so. Keep requests small: one element, one turn, one acceptance test.

## What stays with the director

Decided 2026-11-26: the director no longer approves changes one at a time. He decides at the end of each epoch.
A change has one of three outcomes, set by code from facts about the change:

- **Lands.** It passed its checks and one undo reverses it. This is the default, and includes edits to existing
  tests and to pages. It is listed in the brief with Undo; an edited test is flagged there.
- **Held to the end of the epoch.** Changes to the swarm's own judge: the checks, the urgency rules, the
  scorecard, frozen tests, the model map, the agents' standing briefs, this roadmap. Built and checked as usual,
  then put to the director as one batch with one yes or no.
- **Asks now.** What undo cannot reverse: installing software, spending, publishing, deleting or rewriting
  stored data, anything that reads or moves a token, a new outside service. Also removing a safety check or
  widening a safety limit. Also direction: what a user sees disappear, the scorecard's rows, the next target,
  anything about users' ideas, prints, the bench, parts. Direction is asked as a question with choices.

**Changed by hand on 2026-11-26, and now what the code does:** `swarm/urgency.py` gives these three outcomes.
That file is changed by the director's hand and by no agent. Do not design, request or build a change to it.

**Built by hand on 2026-11-26. Do not build these again, and release any queued item that asks for them as
already done:** the scorecard (step 13: `swarm/scorecard.py`, five rows), the epoch boundary and its end (steps 23
to 27: `swarm/epoch.py`), the live feed (`swarm/events.py`) and the Swarm page as a live map
(`api/static/swarm.html`, `api/static/swarm-map.js`). The Swarm page is not to be redesigned by the swarm; a
viewer item may add to it only when a step here says so. Row five of the scorecard reads "not measured" until
step 21 gives a check that opens a page in a browser.

**How work is handed out, from 2026-11-26.** The Conductor writes a short spec (element, files, done when);
the builder writes its own test and builds in the same turn; code checks the test fails first and judges the rest.
The Conductor reads the test only on hard items, and writes the rare card for the director. There is no Examiner
turn. Prefer one item per step below to several small ones, and keep work on the swarm's own files to one item in
five.

## 1. Epoch 1: the first concept image

Set 2026-11-25 after a product review of everything changed so far (the review, the spec and the plan are in the
director's project as `epoch-1.md`). The finding: almost everything landed so far is the swarm working on itself.
**This section comes first.** Work in the sections below it only when nothing here can move, or when a step here
needs it. Step numbers are not an order; the order is the one written here.

The goal: a person sees concept images for the desk light, drawn around its real parts, and picks one.

12. **Ask the three open questions.** [done] Each as a question with choices, never as an ordinary request: (a) which
    rows the scorecard has, proposing suite pass rate, share of landed items a user would notice, items landed per
    turn, share of landed items undone, and share of viewer items seen in a browser; (b) what a forge builds until
    shells exist: keep the hinged cover and say so on screen, or build no body; (c) whether to add a catalogue
    agent now, since step 16 needs catalogue data and no agent owns it. Do this before anything else.
13. **Measure the scorecard once.** [done] With the rows the director chose. Code produces every number and stores it
    with the log it came from. No agent writes, rounds or recalls a scorecard number.
14. **A token ask points to the bench page.** When something waits on a token, the Swarm page sends the director to
    the field on the bench page and offers no text box of its own.
15. **Run the Space test live.** The live half of step 3, with the token from the store. Then put the choice of
    Space to the director as a question whose options carry each Space's measured numbers.
16. **Mount and access data for the desk light's parts.** For each catalogue part the desk light uses: how it may
    be mounted and what kind of access it needs. Waits on the answer to 12(c).
17. **Lay out the shell.** The same work as step 11, for the desk light first: at least two packings, each with an
    envelope, required openings and a massing render.
18. **The image adapter.** The server asks the chosen Space for three concept images from a packing render and a
    prompt and stores them beside the job. The token never leaves the server. With no token or no answer the
    forge says so plainly and carries on.
19. **The Concept tab.** The idea page shows the candidates over their massing and records the person's pick.
20. **Settle the tray half-state.** From the answer to 12(b): the screen and what the forge builds must agree.
21. **Look at pages before they land.** An acceptance environment that opens a page in a real browser on the Mac
    and checks what a person would see. Use it for every viewer item once it exists.
22. **Measure the scorecard again** and say, from the numbers, whether the epoch made things better.

## 9. The epoch boundary (built by hand, done)

Steps 23 to 27 were built by hand on 2026-11-26 (see the top of this file). They are listed here for the record.

23. **Mark an epoch's start.** [done] Opening an epoch records, by code, a marker on the repo and the scorecard measured
    at that moment, stored on the epoch. Exit: an epoch has a start commit and a start scorecard, each with its log.
24. **Know when an epoch ends.** [done] An epoch carries its target steps and a budget of turns and of cost. It ends when
    the target steps have landed or either budget is spent. Code then measures the scorecard again and stores it
    as the end scorecard. Exit: a test where each of the three conditions ends an epoch and the end scorecard exists.
25. **Keep or undo an epoch.** [done] One action returns the branch to the epoch's start marker by reverts, history kept,
    and reopens the epoch's items with the evidence. Code recommends from the two scorecards; only the director's
    answer carries it out. Exit: a test that undoes a two-item epoch and leaves the suite passing.
26. **The end-of-epoch screen** [done] (viewer, after 24 and 25). One screen on the Swarm page with three decisions: keep
    or undo the epoch, showing the scorecard before and after in plain words; the batch of held changes, each
    named in a line, one yes or no; the next target as a choice. Nothing else on the page waits for him then.
27. **Tripwires.** [done] The swarm pauses itself and says why in the brief when: the suite fails on the branch the main
    checkout is on; two changes are undone in one epoch; an epoch's cost passes its budget; a scorecard row
    falls in a quick measure taken mid-epoch. Exit: a test for each of the four.

The Examiner writes a card only for an ask-now item and for the end-of-epoch screen.

Also wanted, behind the steps above: the Conductor keeps a notebook of where things are in the repo, so it reads
less on each turn.

### At the end of every epoch

Once per epoch, when it ends, and not after each change. Do three things on what the epoch changed, on a planning turn: say what a person using Gadget Forge can do
now that they could not before, and what is half-done or was never looked at; say what the next epoch must deliver
and how it will be judged; and size the work in turns. Put the target to the director as a question with choices.

## 2. Finish the trial epoch

Landed so far: the element map owns `swarm/secrets.py` and gives `scripts/m2a_space_test.py` to shell; the
bench page, the ideas page, the `bench-setup` skill and `forge_bench` no longer ask the user to print tray
pieces.

1. **The secrets store**, `swarm/secrets.py` (platform). The server process can save the Hugging Face token,
   clear it, read it for its own use and say whether one is set. Kept in a file git does not track and
   worktrees do not hold. The answer to "is one set" never holds any part of the token. Exit: its tests pass.
2. **The token field on the bench page** (viewer), after the store. A password field, Save, Remove, and a line
   saying set or not set. Nothing shown, logged, returned or written to the database ever holds the token.
   Exit: a test that searches every response and log line of the flow for the token and finds nothing.
3. **The Space test**, `scripts/m2a_space_test.py` (shell), after the store. Decided already, so do not ask again:
   - The stand-in render is `swarm/plan/reference/massing.png`. A first draft of the script is
     `swarm/plan/reference/m2a_space_test_draft.py`. Use it as the starting point.
   - It tries two Spaces, `mcp-tools/FLUX.1-Kontext-Dev` and `prithivMLmods/Flux.2-Klein-Edit-Ultra-Fast`,
     with seeds 7, 11 and 23, and measures for each picture the proportion error and the outline overlap
     against the render. The endpoint names in the draft were never run and may be wrong.
   - It passes when `data/m2a/results.json` and a contact sheet exist with a row for every Space and seed.
     Which Space to keep is the director's choice, made from the contact sheet.
   - The token comes from the secrets store, never from a prompt, a log or an agent. The draft reads `.env`
     itself; change that.
   - The part that calls Hugging Face needs the network and the token, so its acceptance test is `live`
     and will wait for the director. Everything else in the script (reading the render, the two measurements,
     writing the results and the contact sheet from pictures already on disk) can and should be tested as `unit`.
4. **The tray and the cover gate.** The user is no longer told to print a tray, but the mechanical gate still
   builds a hinged cover on one and the idea page still offers a Tray STL. What a user sees in the meantime is
   the director's call: ask.

## 3. Make the swarm keep itself honest (SW2, first part)

5. **Keep every landed test.** Acceptance tests of landed items become permanent tests under `tests/acceptance/` (evaluation). Today they
   stay on the work item and are run once.
6. **One file of checks per stage.** `forge/gates.py` and `method/gates.yaml` hold every stage's checks in one file each, so the electrical and
   shell agents cannot improve their own gate. Split them per stage and give each part to its element.
   Moving a check must not change what it checks; this is high urgency and will be asked.
7. **Pin a dependency.** Pin `mcp` in `requirements.txt` to the major version the server is written for (1.x). Changes what gets
   installed, so it will be asked.
8. **Stopping a conversation stops all of it.** Stopping an idea conversation (`forge/runner.py`) should stop its whole process group, as the swarm's
   turns already do.
9. **Test the checks themselves.** A mutant for every existing gate check: one small defect planted in a passing design, to measure whether
   the check catches it. Start with the electrical gate.

## 4. The scorecard (SW2, epoch zero)

10. **Choose the scorecard's rows.** The scorecard's rows are not decided. Ask the director, proposing rows: gate catch rate on mutants, suite
    pass rate, items landed per turn, revert rate per element, and blind-forge success once a held-out set exists.
    No model writes a scorecard number: code produces each one and stores it with the log it came from.

## 5. Shells (track M)

11. **Lay out the shell.** `shell_layout` (shell): code packs the placed parts of a design into two or three candidate packings and
    states the envelope, the required openings and service access, with a massing render of each. Needs, per
    catalogue part, the mount methods it allows and the kind of access it needs (catalogue; no agent for that
    element yet, so it will wait).

## Not for the swarm yet

The corpus and anything that reads the web (the Corpus agent is switched off). Anything in the catalogue,
goal spec, physics or electrical elements (no agents for them yet): adding those agents is itself a platform
item, and changes what the swarm may do, so it will be asked.
