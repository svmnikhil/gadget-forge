"""The forge's roles are the four crew members: Tesla, Archie, Linus and Steve."""
from pathlib import Path

import yaml

from forge import session

ROOT = Path(__file__).resolve().parents[1]
CREW = {"Tesla", "Archie", "Linus", "Steve"}


def _gates():
    doc = yaml.safe_load((ROOT / "method" / "gates.yaml").read_text())
    return doc["gates"] + doc.get("dormant", [])


def test_role_files_are_exactly_the_crew_plus_the_shadow_reviewer():
    assert {p.stem for p in (ROOT / "roles").glob("*.md")} == CREW | {"Reviewer"}


def test_every_gate_is_worked_by_crew_members_only():
    for g in _gates():
        names = ([g["role"]] if g["role"] else []) + g.get("with", [])
        assert set(names) <= CREW, g["gateId"]


def test_the_electrical_brief_carries_tesla_then_linus():
    gate = next(g for g in _gates() if g["gateId"] == "electrical_bench")
    text = session._role_text(gate)
    assert text.index("# Tesla") < text.index("# Linus")
    assert "bounce" in text


def test_the_goal_spec_is_steves():
    gate = next(g for g in _gates() if g["gateId"] == "goal_spec")
    assert gate["role"] == "Steve" and session._role_text(gate).startswith("# Steve")
