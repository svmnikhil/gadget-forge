"""The Gadget Forge viewer on its own: `python -m gadgetforge`.
Designing happens in the Claude desktop app through the plugin, which also starts this viewer."""
import os
import threading
import webbrowser

import uvicorn

import forge

forge.require_config()
forge.connect()                                   # local database up and migrated before serving
port = int(os.environ.get("PORT", "8000"))
print(f"Gadget Forge viewer: http://localhost:{port}")
if os.environ.get("GF_NO_BROWSER") != "1":
    threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{port}")).start()
uvicorn.run("api.app:app", port=port, log_level="warning")
