"""Solidcraft, the parametric CAD program Archie models in (https://solidcraft.io, the `solidcraft` Python package).

Archie drives it through its MCP server during his gate. Gadget Forge's own code uses the same program from the
command line to rebuild a saved design, so a gate never trusts a mesh the model handed in, and to draw a picture
of it. The package downloads its program (about 106 MB) into the user's cache the first time it runs.

File access: the MCP server is started with one folder it may read and write, the turn's body folder, and
refuses every other path. Hidden files are out of its reach by default.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SERVER = "solidcraft"
# The tools Archie may call. Each is a tool of Solidcraft's MCP server; file commands inside them stay in the
# allowed folder.
TOOLS = ["find_commands", "call_command", "batch", "inspect_design", "measure", "body_topology", "skill_reference",
         "screenshot", "pending"]


def cli():
    """The `solidcraft` command of this Python environment, or one on PATH, or None. GF_CAD_OFF turns it off
    (tests that do not model anything set it)."""
    if os.environ.get("GF_CAD_OFF"):
        return None
    beside = Path(sys.executable).parent / "solidcraft"
    if beside.exists():
        return str(beside)
    return shutil.which("solidcraft") or shutil.which("solidcraft-cli")


def tool_names():
    return [f"mcp__{SERVER}__{t}" for t in TOOLS]


def mcp_server(folder):
    """The MCP config entry for a headless session that may touch only `folder`. None when Solidcraft is not installed."""
    c = cli()
    if not c:
        return None
    Path(folder).mkdir(parents=True, exist_ok=True)
    return {"command": c, "args": ["mcp", "--headless", "--require-allow-path", "--allow-path", str(folder), "--compact"]}


def _run(args, timeout=300):
    r = subprocess.run([cli(), *args], capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def version():
    """Solidcraft's version line, or None. Does not download anything."""
    try:
        from importlib.metadata import version as v
        return v("solidcraft")
    except Exception:
        return None


def downloaded():
    """True once the program itself is in the cache (it is fetched on first use)."""
    try:
        from solidcraft import _download
        return bool(_download.cached(version()))
    except Exception:
        return False


def rebuild(design, out_stl, timeout=300):
    """Rebuild a saved design from its own feature list and export every body as one STL.
    Returns (ok, log). A feature that fails fails the rebuild and nothing is written."""
    if not cli():
        return False, "Solidcraft is not installed"
    code, log = _run(["run", "--in", str(design), "--out", str(out_stl), "--quiet"], timeout)
    return code == 0 and Path(out_stl).exists(), log[-600:]


def picture(design, out_png, width=960, height=640, timeout=300):
    """A picture of a saved design. Returns True if it was written."""
    if not cli():
        return False
    try:
        code, _ = _run(["snapshot", "--in", str(design), "--out", str(out_png), "--width", str(width), "--height", str(height),
                        "--no-grid", "--no-axes"], timeout)
    except Exception:
        return False
    return code == 0 and Path(out_png).exists()


def smoke(timeout=900):
    """Prove Solidcraft works here: model a 10 x 20 x 30 mm box, save it, rebuild it from the saved file and measure
    the rebuilt mesh. The first call downloads the program. Returns {ok, volume_mm3, detail}."""
    if not cli():
        return {"ok": False, "detail": "Solidcraft is not installed (pip install solidcraft)"}
    import trimesh
    with tempfile.TemporaryDirectory(prefix="gf-solidcraft-") as tmp:
        sc, stl = Path(tmp) / "box.sc", Path(tmp) / "box.stl"
        try:
            code, log = _run(["exec", "--save", str(sc), "solid.box", json.dumps({"length": 10, "width": 20, "height": 30})], timeout)
            if code != 0 or not sc.exists():
                return {"ok": False, "detail": log[-400:] or "the box was not saved"}
            ok, log = rebuild(sc, stl)
            if not ok:
                return {"ok": False, "detail": log or "the saved box did not rebuild"}
            mesh = trimesh.load(str(stl))
            vol = round(float(mesh.volume), 1)
            good = bool(mesh.is_watertight) and abs(vol - 6000) < 6
            return {"ok": good, "volume_mm3": vol, "detail": f"a 10 x 20 x 30 mm box rebuilt as a closed solid of {vol} mm3 (6000 expected)"}
        except Exception as e:
            return {"ok": False, "detail": f"{type(e).__name__}: {e}"[:400]}
