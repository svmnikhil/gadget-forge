# Gadget Forge

Turn a plain-language gadget idea into a verified benchtop design: a dev board on a breadboard with
off-the-shelf parts, wired, checked and shown in 3D.

Claude (in the desktop app) does the design thinking through the plugin in `plugin/gadgetforge`. This
repository is everything else, and it never calls a model:

| Piece | Where |
|---|---|
| Session: start, brief, submit, merge; state lives in the ledger | `forge/session.py` |
| Local MCP server exposing the session as tools, and starting the viewer | `gadgetforge/mcp_server.py` |
| Gates: code that decides whether a design passed | `forge/gates.py`, `forge/bench.py`, `method/gates.yaml` |
| Breadboard placement, jumper routing, pre-power checks, DC solver | `forge/bench.py`, `forge/sim.py` |
| Ledger of every action, planned up front, in the local MongoDB (Atlas optional) | `forge/ledger.py` |
| Conversations: the thread per idea, and the runner that hands viewer messages to Claude Code | `forge/thread.py`, `forge/runner.py` |
| What the screens say: stale, stalled, pending, change summary | `forge/views.py` |
| One folder per idea, one branch per change, merge review for changes | `forge/gitops.py` |
| Parts, dev boards, breadboards, printers | `catalogue/` |
| Reusable printed tray system (standard v1) and its generator | `forge/tray.py`, `library/trays/`, `scripts/build_trays.py` |
| Viewer: 3D assembly, wiring, checks, firmware, parts, bench, ledger | `api/` |

## Setup

```
./start.command          # first run: environment and dependencies; the local database sets itself up
```

The database is a local MongoDB Community server owned by Gadget Forge (downloaded once into
`.mongodb/`, data in `data/`, schema migrated on every start by `forge/migrations.py`). A
`MONGODB_URI` in `.env` switches to Atlas or any MongoDB; `python -m scripts.setup_atlas` applies
the schema there once.

Install the plugin from `plugin/gadgetforge` in the Claude desktop app. The viewer is at
http://localhost:7610 (`GF_PORT` changes it). It runs as its own process, started by the plugin or by
`start.command`, and keeps running when the Claude desktop app quits.

Two ways to forge:
- **In the viewer.** Type the idea on the home page, or a change in an idea's conversation. The viewer hands it
  to Claude Code on this computer, signed in with your own Claude plan (install Claude Code and run `claude` once
  in Terminal).
- **In the Claude desktop app.** Say "Forge a desk light with a push button that toggles an LED". What Claude says
  there shows in the viewer's conversation too.

Merging a change onto main is always a button you press in the viewer, after its change summary.

## Tests

```
python -m pytest -q tests
```

Dormant, kept for the V2 PCB step: the KiCad gate (`gate_electrical`) and the old enclosure gate.
Dormant until real shells exist: the mechanical gate (`gate_mechanical_bench`); a job builds no body.

## Licence

Apache License 2.0 with the Commons Clause (see `LICENSE`): use, change and share GadgetForge freely, but you may
not sell it or offer it as a paid hosted service without an agreement with the licensor. This makes GadgetForge
source-available rather than open source. Projects published on the community site are CC BY-SA 4.0.
