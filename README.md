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
| Ledger of every action, planned up front, in MongoDB Atlas | `forge/ledger.py` |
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

Install the plugin from `plugin/gadgetforge` in the Claude desktop app, then say
"Forge a desk light with a push button that toggles an LED". The viewer is at http://localhost:8000.

## Tests

```
python -m pytest -q tests
```

Dormant, kept for the V2 PCB step: the KiCad gate (`gate_electrical`) and the old enclosure gate.
