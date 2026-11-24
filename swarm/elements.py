"""The element map: which element owns which file. Read from swarm/elements.yaml."""
import re
import subprocess
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
ELEMENTS = ("catalogue", "goal_spec_physics", "electrical_firmware", "shell", "viewer", "platform", "corpus",
            "evaluation", "conductor")


def _regex(pattern):
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r"\Z")


def load(path=None):
    """{element: {"files": [compiled patterns], "tests": [paths]}}. Refuses an element the swarm does not know."""
    raw = yaml.safe_load(Path(path or ROOT / "swarm" / "elements.yaml").read_text())["elements"]
    unknown = set(raw) - set(ELEMENTS)
    if unknown:
        raise ValueError(f"unknown element(s) in elements.yaml: {sorted(unknown)}")
    return {name: {"files": [_regex(p) for p in (spec or {}).get("files", [])],
                   "tests": list((spec or {}).get("tests", []))} for name, spec in raw.items()}


@lru_cache(maxsize=None)
def _default():
    return load()


def owners(path, emap=None):
    """Every element whose patterns match the path. A healthy map gives exactly one."""
    emap = emap or _default()
    return sorted(name for name, spec in emap.items() if any(rx.match(path) for rx in spec["files"]))


def owner(path, emap=None):
    """The one element that owns the path, or None when the map has no owner or more than one."""
    found = owners(path, emap)
    return found[0] if len(found) == 1 else None


def tests_of(element, emap=None):
    return list((emap or _default()).get(element, {}).get("tests", []))


def tracked(repo=None):
    out = subprocess.run(["git", "ls-files"], cwd=str(repo or ROOT), capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if line]


def problems(paths, emap=None):
    """[(path, owners)] for every path that does not have exactly one owner."""
    return [(p, o) for p, o in ((p, owners(p, emap)) for p in paths) if len(o) != 1]
