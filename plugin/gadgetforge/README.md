# Gadget Forge plugin

Design benchtop gadgets with Claude. Claude does the design thinking on your Claude plan; Gadget Forge runs on
your computer and does the placing, wiring, checking, record-keeping and the 3D view. No model API key is used.

## Components

| Component | What it does |
|---|---|
| Skill `forge-gadget` | The design workflow: bench, start, brief, design, submit, fix, finish |
| Skill `bench-setup` | Choose board, breadboard and printer; which tray pieces to print |
| MCP server `gadgetforge` | Local tools backed by Gadget Forge's code and ledger; also starts the viewer at http://localhost:7610 (set GF_PORT / GF_DB_PORT to change the viewer and database ports) |

## Setup

1. Have the Gadget Forge repository at `~/Desktop/code/gadgetforge-runner` (or set `GADGETFORGE_HOME` to its folder).
2. Run `start.command` in that folder once (Python environment and dependencies; no accounts, no keys).
3. Install this plugin and restart Claude. On first use Gadget Forge downloads MongoDB Community once
   (~120 MB, from MongoDB's own servers) and runs it locally; all data stays on this computer. Optional:
   a `MONGODB_URI` line in the repo's `.env` switches to Atlas for a database shared between computers.

## Usage

- "Set up my bench" 
- "Forge a desk light with a push button that toggles an LED"
- "Change my desk light so the LED fades in"
- "Where is my last Gadget Forge job?"
