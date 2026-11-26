"""W-480bbefe: the platform element owns swarm/scorecard.py and tests/test_swarm_scorecard.py before they exist."""
from pathlib import Path

import pytest
import yaml

from swarm import elements

REPO = Path(__file__).resolve().parents[2]
NEW = ["swarm/scorecard.py", "tests/test_swarm_scorecard.py"]
# the map as it stood before this item: every entry must still sit under the same element
BEFORE = {
    "catalogue": ["catalogue/**", "scripts/fetch_datasheets.py"],
    "goal_spec_physics": ["forge/sim.py", "roles/Strategist.md", "roles/Physics.md"],
    "electrical_firmware": ["forge/bench.py", "forge/firmware.py", "forge/kicad_netlist.py", "sim/**",
                            "roles/Electrical.md", "tests/test_lamp.py"],
    "shell": ["forge/cover.py", "forge/mech.py", "forge/tray.py", "forge/render.py", "library/**",
              "scripts/build_trays.py", "scripts/m2a_space_test.py", "roles/Mechanical.md",
              "forge/shell_layout.py", "scripts/shell_layout.py"],
    "viewer": ["api/**", "docs/ui-audit-*.md", "tests/test_viewer_conversation.py"],
    "platform": [".env.example", ".gitignore", "README.md", "requirements.txt", "start.command", "demo/**",
                 "forge/__init__.py", "forge/gates.py", "forge/gates_common.py", "forge/gates_goal_spec.py",
                 "forge/gates_physics.py", "forge/gates_electrical.py", "forge/gates_mechanical.py",
                 "forge/gitops.py", "forge/hashes.py", "forge/learnings.py", "forge/ledger.py",
                 "forge/localdb.py", "forge/migrations.py", "forge/plan.py", "forge/runner.py",
                 "forge/session.py", "forge/thread.py", "forge/toolchain.py", "forge/views.py",
                 "gadgetforge/**", "method/**", "plugin/**", "roles/Reviewer.md", "scripts/setup_atlas.py",
                 "scripts/spike_headless.py", "scripts/sw1_step0.py", "scripts/sw1_step0.command",
                 "scripts/restart_viewer.command", "swarm/__init__.py", "swarm/elements.py",
                 "swarm/elements.yaml", "swarm/queue.py", "swarm/gate.py", "swarm/tools.py", "swarm/apply.py",
                 "swarm/views.py", "swarm/director.py", "tests/test_swarm_director.py",
                 "tests/test_swarm_page.py", "swarm/agents/**", "tests/test_swarm_tools.py",
                 "swarm/models.yaml", "swarm/supervisor.py", "swarm/secrets.py", "tests/test_swarm_secrets.py",
                 "scripts/sw1_profile_probe.py", "scripts/sw1_profile_probe.command", "swarm/urgency.py",
                 "tests/conftest.py", "tests/test_flow.py", "tests/test_swarm_elements.py",
                 "tests/test_swarm_queue.py", "tests/test_swarm_urgency.py", "tests/test_swarm_supervisor.py",
                 "docs/sw1-report.md"],
    "corpus": ["corpus/**"],
    "evaluation": ["swarm/checks.py", "tests/test_swarm_checks.py", "tests/acceptance/**", "evaluation/**"],
    "conductor": ["swarm/decisions.yaml", "swarm/plan/**"],
}


def _raw():
    return yaml.safe_load((REPO / "swarm" / "elements.yaml").read_text())["elements"]


def _emap():
    return elements.load(REPO / "swarm" / "elements.yaml")


@pytest.mark.parametrize("path", NEW)
def test_platform_is_the_single_owner(path):
    emap = _emap()
    assert elements.owners(path, emap) == ["platform"]
    assert elements.owner(path, emap) == "platform"


@pytest.mark.parametrize("path", NEW)
def test_the_path_is_listed_by_name_under_platform_and_nowhere_else(path):
    # a literal entry, not a wider pattern that would hand the platform agent more than these two files
    raw = _raw()
    assert raw["platform"]["files"].count(path) == 1
    for name, spec in raw.items():
        if name != "platform":
            assert path not in (spec or {}).get("files", []), f"{path} is also listed under {name}"


@pytest.mark.parametrize("element", sorted(BEFORE))
def test_every_entry_owned_before_keeps_its_owner(element):
    raw = _raw()
    files = (raw[element] or {}).get("files", [])
    assert len(files) == len(set(files)), f"{element} lists a file twice"
    for old in BEFORE[element]:
        assert old in files, f"{element} lost {old}"
        for name, spec in raw.items():
            if name != element:
                assert old not in (spec or {}).get("files", []), f"{old} moved or copied to {name}"


def test_every_literal_path_owned_before_resolves_to_the_same_owner():
    emap = _emap()
    for element, entries in BEFORE.items():
        for path in entries:
            if "*" not in path:
                assert elements.owners(path, emap) == [element], f"{path} -> {elements.owners(path, emap)}"


def test_neighbouring_new_files_are_still_unowned():
    # the grant is for the two named files, not for a pattern around them
    emap = _emap()
    for path in ["swarm/scorecard_extra.py", "swarm/scorecard/x.py", "tests/test_swarm_scorecard_extra.py",
                 "swarm/scorecard.yaml"]:
        assert elements.owners(path, emap) == [], f"{path} is owned by {elements.owners(path, emap)}"


def test_every_tracked_file_still_has_exactly_one_owner():
    emap = _emap()
    assert set(emap) == set(elements.ELEMENTS)
    bad = elements.problems(elements.tracked(REPO), emap)
    assert not bad, "files without exactly one owner: " + "; ".join(f"{p} -> {o or 'nobody'}" for p, o in bad[:20])
