"""What is installed on this machine for Gadget Forge's optional tools, reported before a job starts.

The Claude desktop app launches the MCP server with a short PATH (no Homebrew), so a tool that is
installed can look missing. `extend_path()` adds the usual install locations once, at import of
`forge`, so the firmware gate, this report and the Claude Code runner all see the same tools.
"""
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXTRA_BIN = ["/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local" / "bin"),
             str(Path.home() / ".claude" / "local"), str(Path.home() / ".npm-global" / "bin")]


def extend_path():
    parts = os.environ.get("PATH", "").split(os.pathsep)
    add = [p for p in EXTRA_BIN if p not in parts and Path(p).is_dir()]
    if add:
        os.environ["PATH"] = os.pathsep.join(parts + add)


def _version(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
        out = (r.stdout or r.stderr).strip().splitlines()
        return out[0][:80] if r.returncode == 0 and out else None
    except Exception:
        return None


def report():
    """One row per tool: what it is for, whether it is ready, and how to install it if not."""
    extend_path()
    rows = []

    def row(tool, purpose, ok, detail, fix):
        rows.append({"tool": tool, "for": purpose, "ready": bool(ok), "detail": detail, "fix": None if ok else fix})

    cli = shutil.which("arduino-cli")
    avr = shutil.which("avr-gcc")
    row("arduino-cli", "compiling the firmware", cli or avr,
        (_version([cli, "version"]) or "installed") if cli else ("avr-gcc fallback with the minimal core shim" if avr else "not found"),
        "brew install arduino-cli && arduino-cli core install arduino:avr")
    node = shutil.which("node")
    row("node", "simulating the firmware", node, (_version([node, "--version"]) or "installed") if node else "not found",
        "brew install node")
    avr8 = (ROOT / "sim" / "node_modules" / "avr8js").exists()
    row("avr8js", "the simulated ATmega328P", avr8, "installed in sim/" if avr8 else "not installed",
        "run start.command again (it installs avr8js when node is present)")
    from . import solidcraft
    cad = solidcraft.cli()
    row("solidcraft", "modelling the printed body", cad,
        (f"{solidcraft.version() or 'installed'}" + ("" if solidcraft.downloaded() else "; its program (about 106 MB) downloads the first time it runs"))
        if cad else "not found", "restart Gadget Forge (it installs the solidcraft package), or: pip install solidcraft")
    claude = shutil.which("claude")
    row("claude", "the viewer's conversations (Claude Code on your plan)", claude,
        (_version([claude, "--version"]) or "installed") if claude else "not found",
        "install Claude Code, then run `claude` once in Terminal to sign in")
    ready = all(r["ready"] for r in rows)
    firmware_ready = rows[0]["ready"] and rows[1]["ready"] and rows[2]["ready"]
    body_ready = bool(cad)
    if ready:
        summary = "everything is installed"
    elif not firmware_ready:
        summary = "firmware behaviour will be recorded as not checked until the missing tools are installed"
    else:
        summary = "firmware checks are ready; the viewer's conversations need Claude Code"
    return {"ready": ready, "firmware_verifiable": firmware_ready, "body_modellable": body_ready, "summary": summary, "tools": rows}
