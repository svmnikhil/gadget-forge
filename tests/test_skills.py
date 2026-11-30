"""Archie's skills: each given only to a gadget it applies to, chosen by code from the spec and the user's choices."""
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
