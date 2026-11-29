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


def test_wiring_is_teslas_gate_and_firmware_is_linuss():
    by = {g["gateId"]: g for g in _gates()}
    assert by["electrical_bench"]["role"] == "Tesla" and "with" not in by["electrical_bench"]
    assert by["firmware_bench"]["role"] == "Linus"
    assert session._role_text(by["firmware_bench"]).startswith("# Linus") and "bounce" in session._role_text(by["firmware_bench"])
    order = [g["gateId"] for g in yaml.safe_load((ROOT / "method" / "gates.yaml").read_text())["gates"]]
    assert order.index("electrical_bench") < order.index("firmware_bench") < order.index("merge_review")


def test_a_gate_can_bring_a_second_member_and_the_job_keeps_it():
    from forge import plan
    gate = {"gateId": "x", "role": "Tesla", "with": ["Linus"]}
    text = session._role_text(gate)
    assert text.index("# Tesla") < text.index("# Linus")
    assert [g["gateId"] for g in plan.plan_gates()[0] if "with" in g] == ["design_choices"]   # the whole crew offers the choices


def test_the_goal_spec_is_steves():
    gate = next(g for g in _gates() if g["gateId"] == "goal_spec")
    assert gate["role"] == "Steve" and session._role_text(gate).startswith("# Steve")
