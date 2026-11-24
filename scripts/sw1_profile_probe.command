#!/bin/bash
# SW1 slice 5: check on this Mac that Claude Code holds a swarm session inside its profile. Double-click in Finder.
cd "$(dirname "$0")/.." || exit 1
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin"
if [ ! -x .venv/bin/python ]; then echo "Run start.command once first; the environment is missing."; read -r -p "Press Return to close."; exit 1; fi
.venv/bin/python scripts/sw1_profile_probe.py
read -r -p "Done. Press Return to close."
