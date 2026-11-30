"""Stands in for Gadget Forge while its first install is still running, so Claude can say so instead of failing.

The launcher starts this only when nothing is installed yet and the install takes longer than Claude waits for a
server. The next time Claude starts the plugin, the real server runs.
"""
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("gadgetforge")
HOME = Path(os.environ.get("GF_HOME", "."))


def _last_lines(n=6):
    log = HOME / "data" / "install.log"
    try:
        return log.read_text(errors="replace").strip().splitlines()[-n:]
    except OSError:
        return []


@mcp.tool()
def forge_setup_status() -> dict:
    """Gadget Forge is still installing on this computer (first run only). Call this when the user asks to forge
    or design anything; tell them it is setting up, then to run /mcp and reconnect gadgetforge once it is ready."""
    lines = _last_lines()
    ready = any("is ready" in line for line in lines)
    failed = next((line for line in reversed(lines) if "failed" in line or "did not" in line or "Could not" in line), None)
    return {
        "installing": not ready and not failed,
        "ready": ready,
        "problem": failed,
        "progress": lines,
        "tell_the_user": ("Gadget Forge is ready. Run /mcp and reconnect gadgetforge, then ask again." if ready else
                          f"Setting up Gadget Forge failed: {failed}" if failed else
                          "Gadget Forge is setting itself up for the first time (Python and its libraries, a few "
                          "minutes). Run /mcp and reconnect gadgetforge when it finishes."),
    }


if __name__ == "__main__":
    mcp.run()
