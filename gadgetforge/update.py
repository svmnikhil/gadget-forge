"""The viewer updates itself: fetch the branch, check the new code loads, restart on it.

So nobody has to open a terminal to pull and restart. It only ever moves to a commit that is on this repo's own
remote, only fast-forward, and only when nothing would be lost:

- refused while a model session is running, so a forge is never cut off;
- refused when a tracked file has uncommitted changes;
- if the new code does not import, the checkout is put back exactly where it was and the viewer keeps running.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE = "import api.app, gadgetforge.mcp_server, swarm.forge_run"


class UpdateRefused(Exception):
    """Why an update did not happen, in words a person can read."""


def _git(*args, root=None, check=True):
    r = subprocess.run(["git", *args], cwd=str(root or ROOT), capture_output=True, text=True, timeout=180)
    if check and r.returncode != 0:
        raise UpdateRefused(f"git {' '.join(args[:2])} failed: {(r.stderr or r.stdout).strip().splitlines()[-1][:200] if (r.stderr or r.stdout).strip() else 'no output'}")
    return r.stdout.strip()


def status(root=None):
    """Where the checkout is: branch, commit, and anything that would block an update."""
    root = root or ROOT
    dirty = [line[3:] for line in _git("status", "--porcelain", "--untracked-files=no", root=root).splitlines() if line.strip()]
    return {"branch": _git("rev-parse", "--abbrev-ref", "HEAD", root=root), "commit": _git("rev-parse", "--short", "HEAD", root=root),
            "subject": _git("log", "-1", "--format=%s", root=root), "uncommitted": dirty}


def probe(root=None):
    """None if the code on disk imports, else the last line of why not."""
    r = subprocess.run([sys.executable, "-c", PROBE], cwd=str(root or ROOT), capture_output=True, text=True, timeout=180,
                       env={**os.environ, "GF_NO_BROWSER": "1"})
    return None if r.returncode == 0 else (r.stderr.strip().splitlines() or ["the new code does not import"])[-1][:240]


def install(root=None):
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", "requirements.txt"], cwd=str(root or ROOT),
                       capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise UpdateRefused("installing the new requirements failed: " + (r.stderr.strip().splitlines() or ["no output"])[-1][:200])


def restart(root=None):
    """Start the viewer again on the code now on disk, in place of this process."""
    print("[gadgetforge] updated; restarting the viewer on the new code", flush=True)
    os.environ["GF_NO_BROWSER"] = "1"
    os.chdir(str(root or ROOT))
    os.execv(sys.executable, [sys.executable, "-m", "gadgetforge"])


def update(branch=None, root=None, busy=None, check=probe, deps=install):
    """Move the checkout to the newest commit of `branch` on the remote (default: the branch it is on).
    -> {"updated": bool, "from", "to", "branch", "restart": bool}. Raises UpdateRefused with the reason.
    The caller restarts when `restart` is true; this function never does."""
    root = root or ROOT
    if busy and busy():
        raise UpdateRefused("a session is running; update when it has finished")
    before = status(root)
    if before["uncommitted"]:
        raise UpdateRefused("these files have uncommitted changes: " + ", ".join(before["uncommitted"][:5]))
    branch = branch or before["branch"]
    old = _git("rev-parse", "HEAD", root=root)
    _git("fetch", "origin", branch, root=root)
    new = _git("rev-parse", "FETCH_HEAD", root=root)
    if branch == before["branch"] and new == old:
        return {"updated": False, "from": before["commit"], "to": before["commit"], "branch": branch, "restart": False}
    if branch != before["branch"]:
        if _git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", root=root, check=False):
            _git("checkout", "-q", branch, root=root)
        else:
            _git("checkout", "-q", "-b", branch, "FETCH_HEAD", root=root)
    try:
        _git("merge", "-q", "--ff-only", "FETCH_HEAD", root=root)
        changed = _git("diff", "--name-only", old, "HEAD", root=root).splitlines()
        if "requirements.txt" in changed:
            deps(root)
        why = check(root)
        if why:
            raise UpdateRefused(f"the new code does not load, so nothing was changed: {why}")
    except UpdateRefused:
        if branch != before["branch"]:
            _git("checkout", "-q", before["branch"], root=root, check=False)
        _git("reset", "-q", "--hard", old, root=root, check=False)      # the tree was clean, so this loses nothing
        raise
    return {"updated": True, "from": before["commit"], "to": _git("rev-parse", "--short", "HEAD", root=root),
            "branch": branch, "restart": True, "files": len(changed)}
