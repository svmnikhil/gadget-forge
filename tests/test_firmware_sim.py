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
