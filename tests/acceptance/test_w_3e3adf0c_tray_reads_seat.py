"""W-3e3adf0c: forge.tray.suggest() reads the board's `seat`, falling back to the old mount string."""
import pytest

from forge import tray

BREADBOARD = {"partId": "bb-test", "name": "Test breadboard", "category": "breadboard"}


def board(**fields):
    return {"partId": "board-test", "name": "Test board", "category": "board", **fields}


def suggest_with(monkeypatch, entry):
    parts = {BREADBOARD["partId"]: BREADBOARD, entry["partId"]: entry}
    monkeypatch.setattr(tray, "bench_parts", lambda: parts)
    return tray.suggest("board-test", "bb-test")


def plugs_in(result):
    assert "tray-board-test" not in result["pieces"]
    assert result["pieces"] == ["tray-bb-test", "plate-3x3"]
    assert len(result["notes"]) == 1
    note = result["notes"][0]
    assert "Test board" in note and "plugs into the breadboard" in note and "no tray piece" in note


def test_seat_breadboard_with_a_mount_list_plugs_in(monkeypatch):
    plugs_in(suggest_with(monkeypatch, board(seat="breadboard", mount=["pcb", "cradle"])))


def test_seat_breadboard_without_mount_plugs_in(monkeypatch):
    plugs_in(suggest_with(monkeypatch, board(seat="breadboard")))


def test_old_mount_string_still_plugs_in(monkeypatch):
    plugs_in(suggest_with(monkeypatch, board(mount="breadboard")))


def test_the_two_forms_give_the_same_answer(monkeypatch):
    new = suggest_with(monkeypatch, board(seat="breadboard", mount=["pcb"]))
    old = suggest_with(monkeypatch, board(mount="breadboard"))
    assert new == old


@pytest.mark.parametrize("fields", [{}, {"mount": ["screw"]}, {"seat": "standoffs", "mount": ["screw"]},
                                    {"mount": "screw"}])
def test_a_board_with_neither_gets_its_own_tray_piece(monkeypatch, fields):
    result = suggest_with(monkeypatch, board(**fields))
    assert result["pieces"] == ["tray-bb-test", "tray-board-test", "plate-3x3"]
    assert result["notes"] == []


def test_the_real_nano_still_plugs_in():
    result = tray.suggest("board-nano", "bb-400")
    assert "tray-board-nano" not in result["pieces"]
    assert "tray-bb-400" in result["pieces"]
    assert len(result["notes"]) == 1
