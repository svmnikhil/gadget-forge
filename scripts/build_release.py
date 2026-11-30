"""Build one Gadget Forge release: the code at a commit, as the plugin's launcher installs it.

    python scripts/build_release.py [--version 2026.11.30.57] [--ref HEAD] [--out dist]

Writes dist/gadgetforge-<version>.tar.gz and dist/release.json (version, sha256, size, commit, subject). The archive
is the tracked files at the commit, minus what a user never runs (tests, the community site, docs, demos), plus:
  VERSION            the version, which is how the app knows it was installed by the launcher
  COMMIT             the commit it was built from
  requirements.lock  every library pinned with its hashes (uv, universal, Python 3.12), so each install is the same.
                     Kept in the repo too; refresh it on purpose with:  python scripts/build_release.py --relock

Versions are dates with the build number: <year>.<month>.<day>.<GitHub run number>. Every push to main makes one,
they sort in order, and none is ever reused (the site refuses a second upload under the same version).
"""
import argparse
import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEAVE_OUT = ["tests", "community", "docs", "demo", ".github", "scripts/spike_headless.py"]
VERSION_RE = re.compile(r"^\d{4}\.\d{1,2}\.\d{1,2}\.\d+$")


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def default_version(now=None):
    t = time.gmtime(now)
    return f"{t.tm_year}.{t.tm_mon}.{t.tm_mday}.{int(os.environ.get('GITHUB_RUN_NUMBER', '0'))}"


def lock(out_file):
    """Pin every library with its hashes. Starts from the committed requirements.lock, so pins only move when
    requirements.txt asks for something they do not satisfy: the same commit builds the same release."""
    committed = ROOT / "requirements.lock"
    if committed.exists():
        out_file.write_bytes(committed.read_bytes())
    subprocess.run(["uv", "pip", "compile", "requirements.txt", "--universal", "--python-version", "3.12",
                    "--generate-hashes", "--no-header", "-q", "-o", str(out_file)], cwd=ROOT, check=True)
    return out_file.read_bytes()


def _add(tar, name, data, mode=0o644):
    info = tarfile.TarInfo(name)
    info.size, info.mode, info.mtime = len(data), mode, 0
    tar.addfile(info, io.BytesIO(data))


def build(version, ref="HEAD", out=ROOT / "dist", lock_bytes=None):
    if not VERSION_RE.match(version):
        raise SystemExit(f"version must look like 2026.11.30.57, got {version!r}")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    commit = git("rev-parse", ref).decode().strip()
    subject = git("log", "-1", "--format=%s", ref).decode().strip()
    pathspec = ["."] + [f":(exclude){p}" for p in LEAVE_OUT]
    src = tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", commit, "--", *pathspec)))
    if lock_bytes is None:
        lock_bytes = lock(out / "requirements.lock")
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for m in sorted(src.getmembers(), key=lambda m: m.name):
            if m.name in ("VERSION", "COMMIT", "requirements.lock") or m.name.startswith("pax_global_header"):
                continue
            m.mtime, m.uid, m.gid, m.uname, m.gname = 0, 0, 0, "", ""
            tar.addfile(m, src.extractfile(m) if m.isfile() else None)
        _add(tar, "VERSION", (version + "\n").encode())
        _add(tar, "COMMIT", (commit + "\n").encode())
        _add(tar, "requirements.lock", lock_bytes)
    name = f"gadgetforge-{version}.tar.gz"
    gz = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=gz, mtime=0) as f:      # same commit, same bytes
        f.write(raw.getvalue())
    data = gz.getvalue()
    (out / name).write_bytes(data)
    meta = {"version": version, "file": name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
            "commit": commit, "subject": subject}
    (out / "release.json").write_text(json.dumps(meta, indent=1) + "\n")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default=None)
    ap.add_argument("--ref", default="HEAD")
    ap.add_argument("--out", default=str(ROOT / "dist"))
    ap.add_argument("--relock", action="store_true", help="move every pin to the newest allowed version, then stop")
    a = ap.parse_args()
    if a.relock:
        subprocess.run(["uv", "pip", "compile", "requirements.txt", "--universal", "--python-version", "3.12", "--upgrade",
                        "--generate-hashes", "--no-header", "-q", "-o", "requirements.lock"], cwd=ROOT, check=True)
        sys.exit(print("requirements.lock refreshed; commit it."))
    meta = build(a.version or default_version(), a.ref, a.out)
    json.dump(meta, sys.stdout, indent=1)
    print()
