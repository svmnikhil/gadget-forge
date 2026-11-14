"""GadgetForge in one command: `python -m gadgetforge`. One URL, runner supervised in the background."""
import os
import threading
import webbrowser

import uvicorn

import forge

forge.require_config()
os.environ["GF_SUPERVISE"] = "1"
port = int(os.environ.get("PORT", "8000"))
print(f"GadgetForge: http://localhost:{port}")
if os.environ.get("GF_NO_BROWSER") != "1":
    threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{port}")).start()
uvicorn.run("api.app:app", port=port, log_level="warning")
