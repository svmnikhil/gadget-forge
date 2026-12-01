"""The simulator puts the sensor's real voltages on the pin and saves what the display showed."""
import json
import shutil
from pathlib import Path

import pytest

from forge import firmware as fw
from forge import gates_electrical

SKETCH = (Path(__file__).parent / "data" / "face.ino")
BEH = [{"name": "Dry soil", "sense": {"moisture": 0.1}, "expect_show": "sad face"},
       {"name": "Wet soil", "sense": {"moisture": 0.9}, "expect_show": "happy face"}]
needs_tools = pytest.mark.skipif(bool(fw.sim_hint()) or (not shutil.which("arduino-cli") and not shutil.which("avr-gcc")),
                                 reason="no firmware compiler or simulator on this machine")


@pytest.fixture
def hexfile(monkeypatch):
    monkeypatch.delenv("GF_FW_OFF", raising=False)
    hexf, log = fw.compile_sketch(SKETCH.read_text())
    assert hexf, log
    return hexf


@needs_tools
def test_a_falling_sensor_is_simulated_with_its_own_voltages(hexfile, tmp_path):
    """The sketch treats a low voltage as wet, as a capacitive probe is. With the probe's voltages declared, dry
    soil draws the sad face; with the old assumption (more volts = more reading) the same sketch draws the happy one."""
    right, _ = fw.simulate(hexfile, BEH, None, None, {"moisture": {"pin": "A0", "v0": 2.73, "v1": 1.29}}, True, screens=tmp_path / "a")
    wrong, _ = fw.simulate(hexfile, BEH, None, None, {"moisture": "A0"}, True, screens=tmp_path / "b")
    assert right["ok"]
    dry, wet = right["scenarios"]
    assert dry["display_hash"] != wet["display_hash"]
    assert wrong["scenarios"][0]["display_hash"] == wet["display_hash"]


@needs_tools
def test_each_scenario_screen_is_saved_as_a_picture(hexfile, tmp_path):
    res, _ = fw.simulate(hexfile, BEH, None, None, {"moisture": {"pin": "A0", "v0": 2.73, "v1": 1.29}}, True, screens=tmp_path)
    for row in res["scenarios"]:
        png = tmp_path / row["screen"]
        assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        assert row["lit_pixels"] > 100
    assert [r["screen"] for r in res["scenarios"]] == ["1-dry-soil.png", "2-wet-soil.png"]


def test_the_wiring_gate_wants_the_sensor_voltages():
    src = Path(gates_electrical.__file__).read_text()
    assert "volts_at_0" in src and "cannot tell the readings apart" in src


@needs_tools
def test_named_buttons_are_held_and_the_sound_pin_is_heard(monkeypatch, tmp_path):
    monkeypatch.delenv("GF_FW_OFF", raising=False)
    hexf, log = fw.compile_sketch((Path(__file__).parent / "data" / "pong.ino").read_text())
    assert hexf, log
    beh = [{"name": "Hold up", "press": {"up": 1500}, "expect_show": "paddle at the top", "expect_sound": "beep"},
           {"name": "Hold down", "press": {"down": 300}, "expect_show": "paddle lower", "expect_sound": "silent"},
           {"name": "Nothing pressed", "expect_show": "paddle in the middle", "expect_sound": "silent"}]
    res, slog = fw.simulate(hexf, beh, None, None, {}, True, screens=tmp_path, buttons={"up": "D2", "down": "D3"}, sound="D9")
    assert res, slog
    assert res["ok"], res["scenarios"]
    up, down, idle = res["scenarios"]
    assert up["sound_edges"] >= 2 and down["sound_edges"] == 0
    assert len({up["display_hash"], down["display_hash"], idle["display_hash"]}) == 3
    wrong = [{**beh[1], "expect_sound": "beep"}]
    bad, _ = fw.simulate(hexf, wrong, None, None, {}, True, buttons={"up": "D2", "down": "D3"}, sound="D9")
    assert not bad["ok"] and "no sound" in bad["scenarios"][0]["problems"][0]


@needs_tools
def test_a_screen_drawn_with_one_command_byte_per_message_is_decoded_whole(monkeypatch, tmp_path):
    monkeypatch.delenv("GF_FW_OFF", raising=False)
    hexf, log = fw.compile_sketch((Path(__file__).parent / "data" / "oled_horizontal.ino").read_text())
    assert hexf, log
    res, _ = fw.simulate(hexf, [{"name": "on", "expect_show": "bottom row lit"}], None, None, {}, True, screens=tmp_path)
    assert res["scenarios"][0]["lit_pixels"] == 128 * 8                  # the bottom 8 rows, not the top
    from PIL import Image
    im = Image.open(tmp_path / res["scenarios"][0]["screen"]).convert("L")
    w, h = im.size
    assert im.getpixel((w // 2, h - 2)) > 128 and im.getpixel((w // 2, 2)) < 64


@needs_tools
def test_a_knob_is_turned_in_simulation(monkeypatch):
    """The focus timer's firmware 'passed' with none of its scenarios run: the simulator could not turn a knob. A
    scenario's knob position is now the voltage on the pin that reads 'knob'."""
    monkeypatch.delenv("GF_FW_OFF", raising=False)
    hexf, log = fw.compile_sketch((Path(__file__).parent / "data" / "knob.ino").read_text())
    assert hexf, log
    beh = fw.as_readings([{"name": "knob low", "knob": 0.1, "expect_led": "off"},
                          {"name": "knob high", "knob": 0.9, "expect_led": "on"}])
    assert beh[0]["sense"] == {"knob": 0.1} and "knob" not in beh[0]
    res, slog = fw.simulate(hexf, beh, None, "D9", {"knob": {"pin": "A0", "v0": 0.0, "v1": 5.0}}, False)
    assert res and res["ok"] and not res["not_simulated"], slog
    wrong, _ = fw.simulate(hexf, fw.as_readings([{"name": "knob low", "knob": 0.1, "expect_led": "on"}]), None, "D9",
                           {"knob": {"pin": "A0", "v0": 0.0, "v1": 5.0}}, False)
    assert not wrong["ok"]                                                  # and a wrong expectation is caught

