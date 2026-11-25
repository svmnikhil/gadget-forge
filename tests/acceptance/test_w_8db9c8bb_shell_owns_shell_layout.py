"""W-8db9c8bb: the shell element owns forge/shell_layout.py and scripts/shell_layout.py before they exist."""
from pathlib import Path

import pytest
import yaml

from swarm import elements

REPO = Path(__file__).resolve().parents[2]
NEW = ["forge/shell_layout.py", "scripts/shell_layout.py"]
SHELL_BEFORE = ["forge/cover.py", "forge/mech.py", "forge/tray.py", "forge/render.py", "library/**",
                "scripts/build_trays.py", "scripts/m2a_space_test.py", "roles/Mechanical.md"]


def _raw():
    return yaml.safe_load((REPO / "swarm" / "elements.yaml").read_text())["elements"]


@pytest.mark.parametrize("path", NEW)
def test_shell_is_the_single_owner(path):
    emap = elements.load(REPO / "swarm" / "elements.yaml")
    assert elements.owners(path, emap) == ["shell"]
    assert elements.owner(path, emap) == "shell"


@pytest.mark.parametrize("path", NEW)
def test_the_path_is_listed_by_name_under_shell_and_nowhere_else(path):
    # a literal entry, not a wider pattern that would hand the shell agent more than these two files
    raw = _raw()
    assert path in raw["shell"]["files"]
    for name, spec in raw.items():
        if name != "shell":
            assert path not in (spec or {}).get("files", []), f"{path} is also listed under {name}"


def test_shell_gains_exactly_these_two_entries():
    files = _raw()["shell"]["files"]
    assert len(files) == len(set(files)), "shell lists a file twice"
    for old in SHELL_BEFORE:
        assert old in files, f"shell lost {old}"
    for path in NEW:
        assert files.count(path) == 1


def test_neighbouring_new_files_are_still_unowned():
    # the grant is for the two named files, not for a pattern around them
    emap = elements.load(REPO / "swarm" / "elements.yaml")
    for path in ["forge/shell_layout_extra.py", "scripts/shell_layout_extra.py", "forge/shell_layout/x.py"]:
        assert elements.owners(path, emap) == [], f"{path} is owned by {elements.owners(path, emap)}"


def test_every_tracked_file_still_has_exactly_one_owner():
    emap = elements.load(REPO / "swarm" / "elements.yaml")
    assert set(emap) == set(elements.ELEMENTS)
    bad = elements.problems(elements.tracked(REPO), emap)
    assert not bad, "files without exactly one owner: " + "; ".join(f"{p} -> {o or 'nobody'}" for p, o in bad[:20])
