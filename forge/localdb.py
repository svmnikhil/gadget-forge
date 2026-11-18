"""The local database: MongoDB Community running on the user's own machine, owned by Gadget Forge.

No account, no IP access list, works offline. On first use this downloads the official Community
binary from MongoDB's servers (it is never bundled with the plugin), starts it on Gadget Forge's own
port as a single-node replica set (change streams need one), and leaves it running as a quiet local
daemon. Data lives in data/db inside the repo, gitignored: deleting the repo deletes the queue,
ledger and lessons, but never the designs, which live in the ideas git repository.

Pointing MONGODB_URI at Atlas (or any MongoDB) in .env opts out of all of this.
"""
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

MONGOD_VERSION = "8.0.38"      # pinned; bumping it is a deliberate change (see migrations.py)
ROOT = Path(__file__).resolve().parent.parent
_PIN = ROOT / "data" / "PORT"
# default moved off 27817; an existing data dir keeps the port its replica set was initiated
# with (the recorded rs config names 127.0.0.1:<port>), so old installs are never stranded.
# A data dir from before the pin file existed is a 27817-era install.
PORT = (int(_PIN.read_text().strip()) if _PIN.exists()
        else 27817 if (ROOT / "data" / "db").exists()
        else int(os.environ.get("GF_DB_PORT", "27610")))
REPLSET = "gf"
URI = f"mongodb://127.0.0.1:{PORT}/?directConnection=true"


def is_local(uri):
    return uri == URI or f"127.0.0.1:{PORT}" in uri or f"localhost:{PORT}" in uri


def _say(msg):
    print(f"[gadgetforge db] {msg}", file=sys.stderr, flush=True)


def _tarball():
    arch = platform.machine().lower()
    if platform.system() == "Darwin":
        arch = "arm64" if arch in ("arm64", "aarch64") else "x86_64"
        return f"https://fastdl.mongodb.org/osx/mongodb-macos-{arch}-{MONGOD_VERSION}.tgz"
    arch = "aarch64" if arch in ("arm64", "aarch64") else "x86_64"
    return f"https://fastdl.mongodb.org/linux/mongodb-linux-{arch}-ubuntu2204-{MONGOD_VERSION}.tgz"


def _mongod():
    return ROOT / ".mongodb" / MONGOD_VERSION / "bin" / "mongod"


def ensure_binary():
    """Download and unpack the pinned mongod once; ~120 MB from MongoDB's own servers."""
    exe = _mongod()
    if exe.exists():
        return exe
    url = _tarball()
    dest = exe.parent.parent
    _say(f"first run: downloading MongoDB Community {MONGOD_VERSION} ({url})")
    tmp = ROOT / ".mongodb" / "download.tgz"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(url, tmp)
    with tarfile.open(tmp) as tf:
        top = tf.getnames()[0].split("/")[0]
        tf.extractall(ROOT / ".mongodb")
    (ROOT / ".mongodb" / top).rename(dest)
    tmp.unlink()
    exe.chmod(0o755)
    out = subprocess.run([str(exe), "--version"], capture_output=True, text=True)
    if MONGOD_VERSION not in out.stdout:
        raise RuntimeError(f"downloaded mongod reports a different version: {out.stdout[:120]}")
    _say(f"installed into {dest}")
    return exe


def _ping(client_cls, timeout_s=1.5):
    try:
        c = client_cls(URI, serverSelectionTimeoutMS=int(timeout_s * 1000))
        c.admin.command("ping")
        return c
    except Exception:
        return None


def ensure_running():
    """Start the local server if it is not already up; initiate the replica set on first boot.
    Returns the URI. Raises with a plain message when the machine cannot run or fetch mongod."""
    from pymongo import MongoClient
    c = _ping(MongoClient)
    if c is None:
        exe = ensure_binary()
        data, logs = ROOT / "data" / "db", ROOT / "data"
        data.mkdir(parents=True, exist_ok=True)
        if not _PIN.exists():
            _PIN.write_text(str(PORT))  # the replica set is initiated with this host:port; pin it
        for stale in [data / "mongod.lock"]:
            if stale.exists() and not _ping(MongoClient, 0.5):
                stale.unlink()                       # a previous unclean shutdown; mongod recovers from the journal
        _say(f"starting mongod on 127.0.0.1:{PORT} (data in {data})")
        r = subprocess.run([str(exe), "--dbpath", str(data), "--port", str(PORT), "--bind_ip", "127.0.0.1",
                            "--replSet", REPLSET, "--fork", "--logpath", str(logs / "mongod.log")],
                           capture_output=True, text=True)
        if r.returncode != 0:
            tail = "\n".join((logs / "mongod.log").read_text().splitlines()[-6:]) if (logs / "mongod.log").exists() else r.stdout + r.stderr
            raise RuntimeError(f"mongod would not start (see data/mongod.log):\n{tail}")
        deadline = time.time() + 30
        while c is None and time.time() < deadline:
            time.sleep(0.5)
            c = _ping(MongoClient)
        if c is None:
            raise RuntimeError("mongod started but never answered on its port; see data/mongod.log")
    try:
        c.admin.command("replSetGetStatus")
    except Exception:
        _say("first boot: initiating the single-node replica set")
        c.admin.command("replSetInitiate", {"_id": REPLSET, "members": [{"_id": 0, "host": f"127.0.0.1:{PORT}"}]})
    deadline = time.time() + 30
    while time.time() < deadline:
        if any(m.get("stateStr") == "PRIMARY" for m in c.admin.command("replSetGetStatus")["members"]):
            return URI
        time.sleep(0.5)
    raise RuntimeError("the local replica set never elected a primary; see data/mongod.log")


def stop():
    """Cleanly stop the local server (the plugin never calls this; the daemon is cheap to keep)."""
    from pymongo import MongoClient
    c = _ping(MongoClient)
    if c is None:
        return False
    try:
        c.admin.command("shutdown")
    except Exception:
        pass                                          # the connection drops as the server exits
    return True


def disk_usage_mb():
    d = ROOT / "data" / "db"
    return round(sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) / 1e6, 1) if d.exists() else 0.0
