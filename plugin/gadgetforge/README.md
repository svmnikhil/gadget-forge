# Gadget Forge plugin

Design benchtop gadgets with Claude. Claude does the design thinking on your Claude plan; Gadget Forge runs on
your computer and does the placing, wiring, checking, record-keeping and the 3D view. No model API key is used.

## Components

| Component | What it does |
|---|---|
| Skill `forge-gadget` | The design workflow: bench, start, brief, design, submit, fix, finish |
| Skill `bench-setup` | Choose dev board, breadboard and 3D printer |
| MCP server `gadgetforge` | Local tools backed by Gadget Forge's code and ledger; also starts the viewer at http://localhost:7610 (set GF_PORT / GF_DB_PORT to change the viewer and database ports) |

## Setup

In Claude Code:

```
/plugin marketplace add saisturaga/gadgetforge-runner
/plugin install gadgetforge@gadgetforge
```

That is all. The first time Claude starts the plugin, `bin/launch` downloads the newest Gadget Forge release from
https://gadgetforge.app, checks it against the checksum the site recorded, and sets up Python and the libraries
with uv (a few minutes, once). New releases install the same way on a later start; the version in use keeps
working meanwhile. To do the setup ahead of time: `curl -fsSL https://gadgetforge.app/install.sh | bash`.

Gadget Forge's crews run on your own Claude plan: the viewer starts the `claude` command you installed and
signed in to. No API key is asked for or used. Install Claude Code and run `claude` once to sign in.

Where things live on a Mac: `~/Library/Application Support/GadgetForge` (your data, your designs and each
installed version). `bash bin/launch where` prints it. On first use Gadget Forge downloads MongoDB Community
once (~120 MB, from MongoDB's own servers) and runs it locally; a `MONGODB_URI` line in that folder's `.env`
switches to Atlas.

Developing Gadget Forge itself: a checkout at `~/Desktop/code/gadgetforge-runner` (or `GADGETFORGE_HOME`) with
its `.venv` is used instead of the installed versions. Set `GF_PACKAGED=1` to try the installed ones.

## Usage

- "Set up my bench" 
- "Forge a desk light with a push button that toggles an LED"
- "Change my desk light so the LED fades in"
- "Where is my last Gadget Forge job?"
