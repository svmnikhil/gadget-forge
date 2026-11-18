#!/bin/bash
# Starts the Gadget Forge MCP server from the user's checkout. stdout is the MCP channel: messages go to stderr.
HOME_DIR="${GADGETFORGE_HOME:-$HOME/Desktop/code/gadgetforge-runner}"
if [ ! -d "$HOME_DIR" ]; then
  echo "Gadget Forge was not found at $HOME_DIR. Clone it there, or set GADGETFORGE_HOME to its folder." >&2; exit 1
fi
cd "$HOME_DIR" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "Gadget Forge is not set up yet. Run $HOME_DIR/start.command once, then restart Claude." >&2; exit 1
fi
# No .env needed: the built-in local database is the default; MONGODB_URI in .env opts in to Atlas.
exec .venv/bin/python -m gadgetforge.mcp_server
