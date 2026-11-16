"""System hashes. Only the systems a gate names in dependsOn are computed."""
import hashlib
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _sha(*chunks):
    h = hashlib.sha256()
    for c in chunks:
        h.update(c if isinstance(c, bytes) else str(c).encode())
    return h.hexdigest()[:16]


def method_hash():
    return _sha((ROOT / "method" / "gates.yaml").read_bytes(), (ROOT / "method" / "method.md").read_bytes())


def kicad_hash(design_dir):
    """KiCad build version + the project's design rules (.kicad_dru and .kicad_pro)."""
    cmd = os.environ.get("KICAD_VERSION_CMD")
    version = subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout.strip() if cmd else "unknown"
    rules = b"".join(p.read_bytes() for p in sorted(Path(design_dir).glob("**/*.kicad_dru"))
                     + sorted(Path(design_dir).glob("**/*.kicad_pro")))
    return _sha(version, rules)


def catalogue_hash():
    """Every part file: a changed pinout or dimension must re-verify the gates that relied on it."""
    files = sorted((ROOT / "catalogue").rglob("*.json"))
    return _sha(*[f.read_bytes() for f in files])


def system_hashes(depends_on, design_dir):
    out = {}
    if "catalogue" in depends_on:
        out["catalogue"] = catalogue_hash()
    if "method" in depends_on:
        out["method"] = method_hash()
    if "kicad" in depends_on:
        out["kicad"] = kicad_hash(design_dir)
    return out


def input_hash(paths):
    return _sha(*[Path(p).read_bytes() for p in sorted(paths) if Path(p).exists()])
