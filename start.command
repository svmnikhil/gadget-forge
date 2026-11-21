#!/bin/bash
# Gadget Forge: set up (first run), update, and open the viewer. Double-click in Finder, or run ./start.command
# Designing happens in the Claude desktop app through the Gadget Forge plugin; this prepares the machine.
cd "$(dirname "$0")" || exit 1
if [ -f ../gadgetforge-runner.bundle ]; then          # an update dropped next to the folder
  git pull -q --ff-only ../gadgetforge-runner.bundle main 2>/dev/null && echo "Updated from the bundle."
fi
PY=""
for c in python3.12 python3.13 python3.11; do command -v "$c" >/dev/null 2>&1 && { PY="$c"; break; }; done
if [ -z "$PY" ]; then
  echo "Python 3.11 or newer was not found. Install it with:  brew install python@3.12"; read -r -p "Press Return to close."; exit 1
fi
if [ ! -d .venv ]; then echo "Creating the environment with $PY ..."; "$PY" -m venv .venv || exit 1; fi
source .venv/bin/activate
if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
  echo "Installing dependencies (a few minutes the first time) ..."
  pip install -q --upgrade pip && pip install -q -r requirements.txt && touch .venv/.installed || { echo "Install failed."; read -r -p "Press Return to close."; exit 1; }
fi
# Firmware toolchain (optional; the gate records honestly when absent). Runs before the viewer starts:
# the viewer keeps this window busy until it stops, so anything after it would never run.
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
if command -v node >/dev/null 2>&1 && [ ! -d sim/node_modules/avr8js ]; then
  (cd sim && npm install --silent) && echo "avr8js simulator installed"
fi
command -v arduino-cli >/dev/null 2>&1 || echo "note: install arduino-cli to compile firmware (brew install arduino-cli; arduino-cli core install arduino:avr)"
command -v node >/dev/null 2>&1 || echo "note: install node to simulate firmware (brew install node)"
command -v claude >/dev/null 2>&1 || echo "note: install Claude Code and run \`claude\` once to sign in, so the viewer can hold conversations"

# No database setup needed: Gadget Forge runs its own local MongoDB (first start downloads it once).
# To use Atlas instead, put a MONGODB_URI line in .env.
GFP="${GF_PORT:-7610}"
if lsof -ti :"$GFP" >/dev/null 2>&1; then
  echo "Gadget Forge is already running. Opening the viewer."; open "http://localhost:$GFP"; exit 0
fi
python -m gadgetforge
read -r -p "Gadget Forge stopped. Press Return to close."

