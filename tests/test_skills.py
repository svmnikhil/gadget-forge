"""The crew's skills: each given only at the gate it is for, to a gadget it applies to, chosen by code."""
import json

from forge import session, skills


def test_every_skill_names_only_known_facts():
    assert skills.problems() == []


def _design(tmp_path, kinds, place=None, power="usb"):
    d = tmp_path / "idea"
    (d / "phase-1").mkdir(parents=True)
    (d / "phase-0").mkdir()
    (d / "phase-1" / "goalspec.json").write_text(json.dumps({"interfaces": [{"id": f"I{i}", "kind": k} for i, k in enumerate(kinds)]}))
    decisions = [{"id": "power", "owner": "Tesla", "question": "q", "options": [{"id": "p", "name": "n", "line": "l", "sets": {"power": power}}]}]
    picks = {"power": "p"}
    if place:
        decisions.append({"id": "place", "owner": "Steve", "question": "q", "options": [{"id": "x", "name": "n", "line": "l", "sets": {"place": place}}]})
        picks["place"] = "x"
    (d / "phase-0" / "choices.json").write_text(json.dumps({"decisions": decisions}))
    (d / "phase-0" / "picks.json").write_text(json.dumps({"picks": picks}))
    return d


def test_a_handheld_game_gets_reach_and_grip_and_a_desk_sensor_does_not(tmp_path):
    pong = _design(tmp_path / "a", ["press", "display", "sound", "usb"], place="in your hand")
    plant = _design(tmp_path / "b", ["display", "sense", "usb"], place="desk, by the pot")
    gate = {"role": "Archie"}
    got = lambda d: session._skill_names(gate, d)["skills"]
    assert {"ergonomics-and-reach", "handheld-form", "viewing", "sound-and-air", "printability"} <= set(got(pong))
    assert "standing-stability" not in got(pong)
    assert {"standing-stability", "viewing", "sound-and-air"} <= set(got(plant))
    assert "ergonomics-and-reach" not in got(plant) and "handheld-form" not in got(plant)
    text = session._role_text(gate, pong)
    assert text.startswith("# Archie") and "printed cap" in text and "20 to 30 mm thick" in text and "must not tip" not in text
    assert "must not tip" in session._role_text(gate, plant)


def test_each_member_gets_only_the_skills_for_the_gate_in_front_of_them(tmp_path):
    pong = _design(tmp_path / "a", ["press", "display", "sound", "usb"], place="in your hand")
    plant = _design(tmp_path / "b", ["display", "sense", "usb"], place="desk, by the pot")
    got = lambda role, check, d: set(session._skill_names({"role": role, "check": check}, d)["skills"])
    # Tesla: numbers at the calculation, inputs and buses only at the wiring, sound only when there is a sound
    assert "the-numbers-first" in got("Tesla", "gate_physics", pong) and "inputs" not in got("Tesla", "gate_physics", pong)
    assert {"inputs", "sound", "buses-and-modules", "circuit-basics"} <= got("Tesla", "gate_electrical_bench", pong)
    assert "sound" not in got("Tesla", "gate_electrical_bench", plant) and "lights" not in got("Tesla", "gate_electrical_bench", plant)
    assert "power-options" not in got("Tesla", "gate_electrical_bench", pong)
    # Linus: buttons and sound for the game, readings for the plant
    assert {"buttons", "displays", "sound", "timing"} <= got("Linus", "gate_firmware_bench", pong)
    assert got("Linus", "gate_firmware_bench", plant) == {"scope-and-structure", "timing", "sensors", "displays"}
    # Steve: the spec's skills at the spec; what he knows about screens is never part of a forge
    steve = got("Steve", "gate_goal_spec", pong)
    assert {"requirements", "interfaces", "how-it-is-used", "acceptance-scenarios", "budget"} <= steve
    assert not {"screens", "brief-and-home-page"} & steve
    assert [n for n, _ in skills.for_member("Steve", {"on_screens"}, "review")] == ["brief-and-home-page", "screens"]
    # the choices gate: the whole crew, each with only what they offer there
    crew = session._skill_names({"role": "Steve", "with": ["Tesla", "Archie", "Linus"], "check": "gate_choices"}, pong)["skills"]
    assert set(crew) == {"asking-the-user", "power-and-runtime", "power-options"}
    # Archie: nothing of his is given before the body
    assert {"layout-before-shape", "what-shows-and-what-hides", "handheld-form"} <= got("Archie", "gate_body", pong)
    text = session._role_text({"role": "Archie", "check": "gate_body"}, pong)
    assert "heard, not seen" in text and "glove for the build" in text and "forge_layout" in text


def test_no_role_file_is_longer_than_a_short_core():
    from pathlib import Path
    for f in (Path(skills.ROOT) / "roles").glob("*.md"):
        assert len(f.read_text().splitlines()) <= 15, f.name


def test_open_walls_bring_their_own_skill(tmp_path):
    import json
    from forge import choices
    d = _design(tmp_path / "a", ["display", "usb"], place="desk")
    assert "open-walls" not in session._skill_names({"role": "Archie", "check": "gate_body"}, d)["skills"]
    off = json.loads((d / "phase-0" / "choices.json").read_text())
    off = choices.with_standard(off)
    (d / "phase-0" / "choices.json").write_text(json.dumps(off))
    got = json.loads((d / "phase-0" / "picks.json").read_text())
    got["picks"]["wall"] = "frame"
    (d / "phase-0" / "picks.json").write_text(json.dumps(got))
    assert "open-walls" in session._skill_names({"role": "Archie", "check": "gate_body"}, d)["skills"]
