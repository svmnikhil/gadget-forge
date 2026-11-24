#!/bin/bash
# Stop the running Gadget Forge viewer and start it again from this folder, so it runs the code that is
# checked out now. Double-click in Finder. Pending migrations apply on start, after a JSON backup.
cd "$(dirname "$0")/.." || exit 1
GFP="${GF_PORT:-7610}"
PIDS=$(lsof -ti :"$GFP" 2>/dev/null)
if [ -n "$PIDS" ]; then echo "Stopping the viewer on port $GFP ..."; kill $PIDS; sleep 2; fi
exec ./start.command
