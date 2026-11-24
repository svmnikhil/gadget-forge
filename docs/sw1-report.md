# SW1 report

Updated 2026-11-24. Branch `sw1`, not pushed. Built from a claude.ai session through the desktop app's
Linux workspace with this folder mounted, not from Claude Code on the Mac. That limit shapes everything
below: the workspace can edit the repo, run Python and git, and reach PyPI, but it cannot run the Mac's
`claude`, the Mac's toolchain, the local MongoDB, or reach Hugging Face.

## Where SW1 stands

| Slice | State | Commit | Evidence |
|---|---|---|---|
| Step 0: spike | Three turns passed on 2026-11-21; two checks still open (below) | n/a | `data/spike-result.json`, a run on the Mac |
| 1 Element map | Built | `19c837b` | 6 unit tests |
| 2 Queue | Built | `a4ed438` | 24 unit tests on an in-memory database; the migration has not run against the real MongoDB |
| 3 Check cascade | Built | `0137915` | 16 unit tests on a throwaway repo, plus one real run on this repo: 133 tests, PASS, 91 s, worktree removed |
| 4 Urgency | Built | `c3f9b75` | 44 unit tests |
| 5 Supervisor | Not started | | needs step 0's open records |
| 6 Tools and agents | Not started | | |
| 7 Swarm page | Not started | | |
| 8 Trial epoch | Not started | | |

Suite at the last commit: 125 passed, 2 skipped (35 passed, 2 skipped before SW1). Run in the Linux
workspace on Python 3.10; not yet run on the Mac's Python 3.12.

## Step 0

Found already done: `scripts/spike_headless.py` ran on the Mac on 2026-11-21 10:57 with Claude Code 2.1.308.
Goal spec verified, session resumed, question ended the turn, no merge attempted, viewer stayed up.
Turns took 50.5 s, 5.6 s and 5.4 s. Claude Code's cost estimate reads 0.34, 0.37, 0.39 USD across the three
turns; the file's total of 1.10 adds a running session figure three times, so the real estimate is about 0.39.

Still open, and both need the Mac:

1. **The Console check.** `consoleClean` is false. Nikhil confirms the Claude Console shows no API usage
   from that run, then runs the spike with `--console-clean`. Until then the spike's verdict is "pending".
2. **What this Claude Code can do.** Version, `--help`, and whether `claude-fable-5-2`, `claude-opus-5-5`
   and `claude-sonnet-5-5` can each be selected by flag. `scripts/sw1_step0.command` records these to
   `data/sw1-step0.json` (three one-word turns). Slice 5's tool profiles and model map are written from
   that file, not from memory of Claude Code's flags.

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

## What the classifier does on real history

Run over the last 18 commits on `main` as if each were one item: 15 high, 3 low. Those commits are whole
sprints of 10 to 30 files, which is not what swarm items look like, so this is not a false-positive rate.
It does show the classifier leans hard toward asking. The real rate needs the trial epoch.

Trial item 3 (take the tray out of the user's path) has not been built, so its urgency has not been
measured. Reading the rules: page and skill text changes with no tray code deleted would come out **low**.
Nothing on the high list covers "removes something a user sees". If that should be asked first, it is a
new line on the list, and that is Nikhil's call.

## Limits not yet enforced

All of slice 5: one session at a time, tool profiles, the secrets store, model by grade. None exists yet.
Nothing has been moved, and no file outside the repo has been created.

## Not verified

- Anything on the Mac: the suite on Python 3.12, migration v5 against the real MongoDB (its backup runs
  first, and it only adds collections), the cascade's timing there.
- The cascade with `mac`, `live` or `bench` acceptance tests actually running.
- Whether the cascade's 91 s per item is acceptable; `--fast` exists but its sample is not tuned.
- The urgency rules against real swarm items.
