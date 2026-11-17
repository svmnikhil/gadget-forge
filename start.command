#!/bin/bash
# Gadget Forge: set up (first run), update, and open the viewer. Double-click in Finder, or run ./start.command
# Designing happens in the Claude desktop app through the Gadget Forge plugin; this only prepares the machine.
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
if [ ! -f .env ]; then
  cp .env.example .env
  echo; echo "A new .env was created. Put your Atlas connection string in MONGODB_URI, save the file, then run this again."
  open -e .env; read -r -p "Press Return to close."; exit 0
fi
if lsof -ti :8000 >/dev/null 2>&1; then
  echo "Gadget Forge is already running (started by Claude). Opening the viewer."; open http://localhost:8000; exit 0
fi
python -m gadgetforge
read -r -p "Gadget Forge stopped. Press Return to close."
