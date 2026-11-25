"""The Gadget Forge viewer: `python -m gadgetforge`. It owns the conversations: the runner inside it hands
messages typed in the viewer to Claude Code on this computer. The plugin starts it as its own process, so it
keeps running when the Claude desktop app quits."""
import os
import threading
import webbrowser

import uvicorn

import forge

forge.require_config()
forge.connect()                                   # local database up and migrated before serving

from api import app as api_app                    # noqa: E402
from forge.runner import Runner                   # noqa: E402

api_app.RUNNER = Runner(forge.connect, user=os.environ.get("GF_USER", "demo"))
api_app.RUNNER.start()
from swarm.supervisor import Supervisor            # noqa: E402

from swarm.supervisor import restart_viewer        # noqa: E402

api_app.SUPERVISOR = Supervisor(forge.connect, user=os.environ.get("GF_USER", "demo"), restart=restart_viewer)
api_app.SUPERVISOR.start()                        # starts paused; the Swarm page turns it on
port = int(os.environ.get("GF_PORT", os.environ.get("PORT", "7610")))
print(f"Gadget Forge viewer: http://localhost:{port}")
if os.environ.get("GF_NO_BROWSER") != "1":
    threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{port}")).start()
uvicorn.run(api_app.app, host="127.0.0.1", port=port, log_level="warning")
