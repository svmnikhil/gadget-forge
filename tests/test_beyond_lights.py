"""A gadget that is not a light: it reads a sensor and shows something on a display."""
import copy
import shutil

import pytest

import forge
from forge import parts, runner, session, tray
from forge.gates_goal_spec import scenario_problems
from tests.test_parts import OLED

SOIL = {
    "name": "Capacitive soil moisture sensor v1.2",
    "category": "sensor",
    "does": "gives a voltage that falls as the soil gets wetter",
    "vendor": {"name": "Example Parts", "country": "CA", "url": "https://parts.example.ca/soil"},
    "price_cad": 4.0,
    "supply": {"v_min": 3.3, "v_max": 5.5, "typ_ma": 5, "max_ma": 8},
    "pins": [{"name": "GND", "function": "ground"}, {"name": "VCC", "function": "power"}, {"name": "AOUT", "function": "analog_out"}],
    "pitch_mm": 2.54, "size_mm": [98, 23, 4],
    "datasheet_url": "https://parts.example.ca/files/soil.pdf",
    "constraints": {"supply_v": "3.3 to 5.5 V", "output_v": "1.2 to 2.5 V"},
    "interface": None,
}
SPEC = {
    "name": "Plant Buddy", "intent": "A plant companion that shows on a small screen whether the plant needs water",
    "use_context": "stands in a plant pot on a windowsill; a person glances at the screen; powered over USB",
    "functional": [{"id": "F1", "text": "when the soil is dry the screen shows a sad face"},
                   {"id": "F2", "text": "when the soil is wet the screen shows a happy face"}],
    "constraints": [{"id": "C1", "text": "parts cost under 25 dollars"}],
    "interfaces": [{"id": "I1", "kind": "display", "need": "read the face from arm's length"},
                   {"id": "I2", "kind": "sense", "need": "the probe sits in the soil"},
                   {"id": "I3", "kind": "usb", "need": "plug in the cable"}],
    "acceptance": [{"name": "dry soil", "sense": {"moisture": 0.1}, "expect_show": "sad face"},
                   {"name": "wet soil", "sense": {"moisture": 0.9}, "expect_show": "happy face"}],
}
PHYSICS = {"calcs_py": 'import json\nprint(json.dumps({"load_current_a": 0.033, "power_w": 0.165, "runtime_h": None, "junction_temp_c": 30}))\n',
           "assumptions_md": "USB power; screen 25 mA worst case, probe 8 mA.\nResults: load_current_a = 0.033 A\n"}
SKETCH = """#include <Wire.h>
const uint8_t PIN_SOIL = A0;
const int WET_ABOVE = 512;
int last = -1;
void show(uint8_t face) { Wire.beginTransmission(0x3C); Wire.write((uint8_t)0x40); Wire.write(face); Wire.endTransmission(); }
void setup() { Wire.begin(); }
void loop() {
  int wet = analogRead(PIN_SOIL) > WET_ABOVE ? 1 : 0;
  if (wet != last) { show(wet ? 0x22 : 0x11); last = wet; }
}
"""
DEAF = SKETCH.replace("int wet = analogRead(PIN_SOIL) > WET_ABOVE ? 1 : 0;", "int wet = analogRead(PIN_SOIL) > 2000 ? 1 : 0;")


def design(oled, soil, firmware=SKETCH, reads="moisture"):
    return {"parts": [{"ref": "DS1", "partId": oled, "value": None}, {"ref": "S1", "partId": soil, "value": None}],
            "nets": [{"name": "V5", "pins": ["U1.5V", "DS1.VCC", "S1.VCC"], "purpose": "supply"},
                     {"name": "SDA", "pins": ["U1.A4", "DS1.SDA"], "purpose": "screen data"},
                     {"name": "SCL", "pins": ["U1.A5", "DS1.SCL"], "purpose": "screen clock"},
                     {"name": "SOIL", "pins": ["U1.A0", "S1.AOUT"], "purpose": "probe voltage"},
                     {"name": "GND", "pins": ["U1.GND", "DS1.GND", "S1.GND"], "purpose": "common return"}],
            "pin_modes": [{"pin": "A4", "mode": "i2c", "purpose": "screen data"}, {"pin": "A5", "mode": "i2c", "purpose": "screen clock"},
                          {"pin": "A0", "mode": "adc", "purpose": "probe", **({"reads": reads, "volts_at_0": 0.0, "volts_at_1": 5.0} if reads else {})}],
            "firmware": firmware,
            "bringup": [{"step": "power", "measure": "5V to GND", "expect": "5 V"},
                        {"step": "probe in air", "measure": "A0 to GND", "expect": "about 2.5 V"},
                        {"step": "probe in water", "measure": "A0 to GND", "expect": "about 1.2 V"}],
            "rationale": "a screen on the I2C pins and a probe on an analogue pin"}


@pytest.fixture()
def db(monkeypatch, tmp_path):
    monkeypatch.setenv("IDEAS_REPO", str(tmp_path / "ideas-repo"))
    monkeypatch.setenv("MONGODB_URI", "mongomock://beyond")
    monkeypatch.setattr(parts, "FETCHED", tmp_path / "fetched.json")
    monkeypatch.setattr(runner, "RUNS", tmp_path / "runs")
    d = forge.connect()
    for c in ("jobs", "actions", "learnings", "ideas", "part_requests", "messages", "runs"):
        d[c].delete_many({})
    return d


def _fetch(db, record):
    rid = parts.need(db, "demo", "plant", None, record["name"], ["runs on 5 V"])["requestId"]
    r = parts.add(db, rid, record, tray.bench_parts())
    assert r["ok"], r
    return r["partId"]


def _to_electrical(db):
    jid = session.start(db, "a plant buddy that shows how thirsty the plant is", user="demo")["jobId"]
    r = session.submit(db, jid, "goal_spec", SPEC)
    assert r["passed"], r["output"]
    r = session.submit(db, jid, "physics_calcs", PHYSICS)
    assert r["passed"], r["output"]
    return jid


def test_scenarios_need_an_outcome_and_two_different_ones():
    assert scenario_problems(SPEC["acceptance"]) == []
    assert any("expects nothing" in p for p in scenario_problems([{"name": "a", "sense": {"m": 0.1}}, {"name": "b", "expect_show": "x"}]))
    same = [{"name": "a", "expect_show": "Face"}, {"name": "b", "expect_show": "face "}]
    assert any("different things" in p for p in scenario_problems(same))
    assert any("0.0 to 1.0" in p for p in scenario_problems([{"name": "a", "sense": {"m": 7}, "expect_show": "x"}, {"name": "b", "expect_show": "y"}]))
    lamp = [{"name": "on", "switch": "on", "expect_led": "on"}, {"name": "off", "switch": "off", "expect_led": "off"}]
    assert scenario_problems(lamp) == []


def test_a_display_and_sensor_gadget_passes_the_goal_spec_and_the_calculations(db):
    _to_electrical(db)


@pytest.mark.parametrize("drop, word", [("display", "display"), ("sense", "sensor reading")])
def test_the_goal_spec_wants_the_interface_a_scenario_relies_on(db, drop, word):
    spec = copy.deepcopy(SPEC)
    spec["interfaces"] = [i for i in spec["interfaces"] if i["kind"] != drop]
    jid = session.start(db, "a plant buddy", user="demo")["jobId"]
    r = session.submit(db, jid, "goal_spec", spec)
    assert not r["passed"] and word in r["output"]


def test_a_sensor_a_scenario_names_must_be_read_by_a_pin(db):
    oled, soil = _fetch(db, OLED), _fetch(db, SOIL)
    jid = _to_electrical(db)
    r = session.submit(db, jid, "electrical_bench", design(oled, soil, reads=None))
    assert not r["passed"] and "no adc pin reads 'moisture'" in r["output"]


def _toolchain():
    return shutil.which("avr-gcc") and shutil.which("node") and not __import__("forge.firmware").firmware.sim_hint()


def test_firmware_that_reads_the_probe_and_changes_the_screen_passes(db, monkeypatch):
    if not _toolchain():
        pytest.skip("firmware toolchain not installed")
    monkeypatch.delenv("GF_FW_OFF", raising=False)
    monkeypatch.setenv("GF_SIM_SETTLE_MS", "300")
    oled, soil = _fetch(db, OLED), _fetch(db, SOIL)
    jid = _to_electrical(db)
    d = design(oled, soil)
    r = session.submit(db, jid, "electrical_bench", d)
    assert r["passed"], r["output"]
    by = {c["id"]: c for c in r["checks"]}
    assert by["sense_pins"]["ok"] and by["module_pins"]["ok"]
    r = session.submit(db, jid, "firmware_bench", {"firmware": d["firmware"], "rationale": "test"})
    assert r["passed"], r["output"]
    by = {c["id"]: c for c in r["checks"]}
    assert by["fw_compile"]["ok"] and by["fw_behaviour"]["ok"] and "2 scenarios pass" in by["fw_behaviour"]["detail"]
    assert "what the display shows" in r["output"]                       # said plainly: not proven


def test_firmware_that_ignores_the_probe_fails(db, monkeypatch):
    if not _toolchain():
        pytest.skip("firmware toolchain not installed")
    monkeypatch.delenv("GF_FW_OFF", raising=False)
    monkeypatch.setenv("GF_SIM_SETTLE_MS", "300")
    oled, soil = _fetch(db, OLED), _fetch(db, SOIL)
    jid = _to_electrical(db)
    assert session.submit(db, jid, "electrical_bench", design(oled, soil))["passed"]
    r = session.submit(db, jid, "firmware_bench", {"firmware": DEAF, "rationale": "test"})
    assert not r["passed"] and "same bytes" in r["output"]
