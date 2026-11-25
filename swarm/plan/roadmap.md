# Roadmap for the swarm

Written 2026-11-24 from the director's plan. The Conductor reads this on a planning turn and hands back
the next few requests. Work top to bottom. A step is done when its exit is true on the branch the main
checkout is on, not when someone says so. Keep requests small: one element, one turn, one acceptance test.

## What stays with the director

Ask, do not decide: anything on the high-urgency list in `swarm/urgency.py`; which outside service to use;
what a user sees disappear; the scorecard's rows; anything about users' ideas; prints, the bench, parts;
typing a token. A question is cheap. A wrong guess that lands is not.

## 1. Finish the trial epoch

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

## 2. Make the swarm keep itself honest (SW2, first part)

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

## 3. The scorecard (SW2, epoch zero)

10. **Choose the scorecard's rows.** The scorecard's rows are not decided. Ask the director, proposing rows: gate catch rate on mutants, suite
    pass rate, items landed per turn, revert rate per element, and blind-forge success once a held-out set exists.
    No model writes a scorecard number: code produces each one and stores it with the log it came from.

## 4. Shells (track M)

11. **Lay out the shell.** `shell_layout` (shell): code packs the placed parts of a design into two or three candidate packings and
    states the envelope, the required openings and service access, with a massing render of each. Needs, per
    catalogue part, the mount methods it allows and the kind of access it needs (catalogue; no agent for that
    element yet, so it will wait).

## Not for the swarm yet

The corpus and anything that reads the web (the Corpus agent is switched off). Anything in the catalogue,
goal spec, physics or electrical elements (no agents for them yet): adding those agents is itself a platform
item, and changes what the swarm may do, so it will be asked.
