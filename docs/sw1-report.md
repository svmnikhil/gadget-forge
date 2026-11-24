# SW1 report

Updated 2026-11-24. Branch `sw1`, not pushed. Built from a claude.ai session through the desktop app's
Linux workspace with this folder mounted, not from Claude Code on the Mac. That limit shapes everything
below: the workspace can edit the repo, run Python and git, and reach PyPI, but it cannot run the Mac's
`claude`, the Mac's toolchain, the local MongoDB, or reach Hugging Face.

## Where SW1 stands

| Slice | State | Commit | Evidence |
|---|---|---|---|
| Step 0: spike | Three turns passed on 2026-11-21; models and flags recorded 2026-11-24; the Console check is still open | n/a | `data/spike-result.json`, a run on the Mac |
| 1 Element map | Built | `19c837b` | 6 unit tests |
| 2 Queue | Built | `a4ed438` | 24 unit tests on an in-memory database; the migration has not run against the real MongoDB |
| 3 Check cascade | Built | `0137915` | 16 unit tests on a throwaway repo, plus one real run on this repo: 133 tests, PASS, 91 s, worktree removed |
| 4 Urgency | Built | `c3f9b75` | 44 unit tests |
| 5 Supervisor | Built and wired into the viewer, paused | `cab8713` | 18 unit tests with a fake `claude`; the two profiles held against the real Claude Code on the Mac (probe, 2026-11-24 17:57) |
| 6 Tools and agents | Built | `d7d913b` | 16 unit tests: the agent's part played by direct tool calls; git, cascade, urgency, merge and revert real, on a throwaway repo. No real agent has used the tools yet |
| 7 Swarm page | Built | `08e7169` | 5 unit tests on the data and the API; the page's script parses. The page has not been looked at in a browser |
| 8 Trial epoch | Not started | | needs the viewer restarted on this branch, then three requests typed into the Swarm page |

Suite at the last commit: 165 passed, 2 skipped (35 passed, 2 skipped before SW1). Run in the Linux
workspace on Python 3.10; not yet run on the Mac's Python 3.12.

## Step 0

Found already done: `scripts/spike_headless.py` ran on the Mac on 2026-11-21 10:57 with Claude Code 2.1.308.
Goal spec verified, session resumed, question ended the turn, no merge attempted, viewer stayed up.
Turns took 50.5 s, 5.6 s and 5.4 s. Claude Code's cost estimate reads 0.34, 0.37, 0.39 USD across the three
turns; the file's total of 1.10 adds a running session figure three times, so the real estimate is about 0.39.

Recorded on the Mac on 2026-11-24 17:35 by `scripts/sw1_step0.command` (`data/sw1-step0.json`):

- Claude Code 2.1.308 at `/opt/homebrew/bin/claude`.
- All three models can be selected by flag, and each turn was answered by the model asked for:
  `claude-fable-5-2`, `claude-opus-5-5`, `claude-sonnet-5-5`. Fable 5.2 printed
  `[claude-code:unrecognized_model]` on stderr and still answered as Fable 5.2; worth watching after an update.
- A one-word turn carries a cost estimate of 0.19 USD on Fable, 0.09 on Opus and 0.05 on Sonnet. That is the
  price of a session's fixed start-up context, and a fresh session per turn pays it every turn.
- Permission controls that exist: `--restricted` (no Bash or other code-running tools, no WebFetch, file tools
  confined to the working directory, user/project/local settings ignored), `--tools`, `--allowedTools` and
  `--disallowedTools` with patterns, `--permission-prompts none`, `--permission-mode`, `--strict-mcp-config`,
  `--settings`, `--setting-sources`, `--add-dir`, `--no-session-persistence`, `--max-budget-usd`.

Still open: **the Console check.** `consoleClean` is false. Nikhil confirms the Claude Console shows no API usage,
   then runs the spike with `--console-clean`. Until then the spike's verdict is "pending".

Proven on the Mac on 2026-11-24 17:57 by `scripts/sw1_profile_probe.command` (`data/sw1-profile-probe.json`),
two real sessions with the supervisor's exact command, judged from disk and the stream: neither could read a
file outside its folder, run a shell command or write outside; both read inside; the read-only profile could
not write inside and the writing profile could. Cost estimate 0.015 and 0.019 USD on Sonnet. The supervisor
refuses to start on a computer where this file is missing or says failed.

## Where the build departed from the brief

- **Order.** The brief says the spike comes first. Slices 1 to 4 were built before step 0 was closed
  because they are plain code with no model, database or network in them, and nothing in them depends on
  what step 0 finds. Slices 5 to 8 do depend on it and were not started.
- **Lapsed leases.** The brief says a lapsed lease returns the item to `queued`. It returns to the status
  it was waiting in before the turn took it (`examined` for a build turn), so the frozen acceptance test is
  kept and not designed again. The second stall blocks the item, as the brief says.
- **An unavailable environment** is reported as verdict `fault` with `unavailable: ["acceptance:mac"]`,
  and the stages that can run here still run. It is never `pass`, and urgency treats it as high.
- **Where the acceptance test lives.** Its text is stored on the work item and written into the trusted
  copy by the cascade. A build branch that contains the test's path at all fails scope, even when the item
  lists that path.
- **The element map is read from the base commit**, so a branch cannot hand itself a file by editing
  `swarm/elements.yaml`.
- **`forge/gates.py` and `method/`** hold every stage's gate checks in one file each. They sit with
  `platform` until they are split per stage. This means the electrical and shell agents cannot yet change
  their own gate without a platform item.
- **The revert brake** trips above 5% once an element has 20 applied changes, and at two reverts before
  that, because below 20 a single revert is already over 5%.
- **Page files are exempt from two rules.** `api/static` markup, styles and scripts skip the limit and
  power-word rules (a `max-width` is not a limit; a "Power & pins" label is not power logic). Every other
  rule still applies to them.

## Slice 5 as built

- **No agent has a shell.** The brief gave element agents python, the test runner and git. A shell that can
  run python can read any file the user can, `.env` included, and Claude Code has no control that prevents
  that. So the capability is off: tests run through `swarm_run` (code, from the trusted copy) and code makes
  every commit, as "Gadget Forge swarm". The Examiner is read-only for the same reason.
- **Secrets: nothing was moved and no file was created outside the repo.** Every session's working directory
  is a worktree under `.loop/worktrees/` (gitignored), which holds tracked files only, and `--restricted`
  confines the file tools to it. `.env` and `data/` are not in a worktree. This rests on `--restricted` doing
  what its help says, which is what the profile probe checks.
- **One session at a time** is a gate inside the viewer process (`swarm/gate.py`). The viewer's idea
  conversations now also run one at a time across ideas, where before they ran one per idea. Claude in the
  desktop app is not counted: Gadget Forge does not start it.
- **A turn that fails or ends without submitting counts as a stall**; the second blocks the item. A sign-in or
  usage-limit error pauses the whole swarm instead of burning stalls.
- **Stopping a turn kills its process group.** Found by test: terminating only `claude` leaves its children
  holding the output pipe. `forge/runner.py` stops idea conversations the old way and likely has the same gap.
- **Migration v6** adds `swarm_turns`. Design and examine turns lease the item where it stands.
- **Not wired in.** `python -m gadgetforge` does not start the supervisor yet; that comes with the Swarm
  page's start and pause control (slice 7), after the tools exist (slice 6).

## Slices 6 and 7 as built

- **A test that already passes is refused by code, not only by the Examiner.** Before a test is frozen, code
  runs it against the current tip; if it passes with nothing built, the item goes back to the Conductor.
- **Agents never touch git.** Code snapshots the worktree at `swarm_run` and at handoff, merges the target
  into the item's branch when the target has moved, and merges to the target with one merge commit. Undo is
  one revert of that commit.
- **A design must stay inside one element.** Work that crosses elements comes back as a split: two to four
  requests in plain words, each designed as its own item. Trial item 1 (token field) will split this way.
- **Notebooks live in `data/swarm/notebooks/`, not in `swarm/agents/`.** Rewriting a tracked file every turn
  would dirty the checkout or need a commit per turn. Briefs are tracked; notebooks are local.
- **Acceptance tests are not added to the suite after an item lands.** They stay on the work item. Making each
  one a permanent regression test is an evaluation item for SW2.
- **Changes land on the branch the main checkout is on.** Today that is `sw1`, not `main`.
- **`requirements.txt` does not pin `mcp`.** The Mac has 1.30.0 and works; a fresh install gets 2.x, where
  `FastMCP` is gone and the plugin's server will not start. Not changed here: it alters what gets installed.
- **The four words** on the page: checked (the cascade passed in full), unchecked, refuted (the last check
  failed, or it was reverted), dead (released). "Confirmed by hand" is a separate mark and nothing sets it yet.

## What the classifier does on real history

Run over the last 18 commits on `main` as if each were one item: 12 high, 6 low. Those commits are whole
sprints of 10 to 30 files, which is not what swarm items look like, so this is not a false-positive rate.
It does show the classifier leans hard toward asking. The real rate needs the trial epoch.

Trial item 3 (take the tray out of the user's path) has not been built, so its urgency has not been
measured. Reading the rules: page and skill text changes with no tray code deleted would come out **low**.
Nothing on the high list covers "removes something a user sees". If that should be asked first, it is a
new line on the list, and that is Nikhil's call.

## Limits not yet enforced

- Shell access for element agents (above): left off, not enforced.
- The Corpus agent's profile (web read, no shell, no edit) is defined and switched off.

## Not verified

- Anything on the Mac: the suite on Python 3.12, migration v5 against the real MongoDB (its backup runs
  first, and it only adds collections), the cascade's timing there.
- The cascade with `mac`, `live` or `bench` acceptance tests actually running.
- Whether the cascade's 91 s per item is acceptable; `--fast` exists but its sample is not tuned.
- The urgency rules against real swarm items.
- A real agent using the three tools: whether the briefs are enough, whether `payload` arrives as the tools
  expect, how many turns an item takes and what that costs on the plan.
- The Swarm page in a browser.
- Migrations v5 to v7 against the real MongoDB.
