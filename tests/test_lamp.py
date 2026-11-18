"""The illumination promotions: a lamp spec must quantify light, and the electrical gate holds designs to it.
Promoted from shadow-review findings on the first live desk-light forge (job 6afd13f0...)."""
import os

import pytest

import forge
from forge import session

LAMP_SPEC = {
    "intent": "A desk lamp whose LED module lights the desk, toggled by its push button",
    "use_context": "sits on the bench tray on a desk; one person presses the button; powered from a 5 V 2 A adapter",
    "functional": [{"id": "F1", "text": "pressing the button toggles the lamp"},
                   {"id": "F2", "text": "when on, the lamp produces at least 150 lm"}],
    "constraints": [{"id": "C1", "text": "parts cost under 25 dollars"}],
    "interfaces": [{"id": "I1", "kind": "press", "need": "press the button through the cover"},
                   {"id": "I2", "kind": "light", "need": "light falls on the desk"},
                   {"id": "I3", "kind": "usb", "need": "plug in the power feed"}],
    "acceptance": [{"name": "pressed", "switch": "on", "expect_led": "on"},
                   {"name": "released", "switch": "off", "expect_led": "off"}],
}

PHYSICS = {"calcs_py": 'import json\nprint(json.dumps({"led_current_a": 0.44, "power_w": 2.3, "runtime_h": None, "junction_temp_c": 55}))\n',
           "assumptions_md": "5 V 2 A feed, 3 W module at ~440 mA.\nResults: led_current_a = 0.44 A\n"}

FIRMWARE = """const uint8_t PIN_LAMP = 9; const uint8_t PIN_BTN = 2;
bool on = false; int last = HIGH;
void setup() { pinMode(PIN_LAMP, OUTPUT); pinMode(PIN_BTN, INPUT_PULLUP); }
void loop() { int r = digitalRead(PIN_BTN); if (r != last && r == LOW) { on = !on; digitalWrite(PIN_LAMP, on); } last = r; }
"""


def lamp_design(emitter="led-module-3w-white", limiter=("res-power-5w", "2.2")):
    return {
        "parts": [{"ref": "PSU1", "partId": "psu-5v-2a", "value": None},
                  {"ref": "LM1", "partId": emitter, "value": None},
                  {"ref": "R1", "partId": limiter[0], "value": limiter[1]},
                  {"ref": "Q1", "partId": "mosfet-irlz44n", "value": None},
                  {"ref": "SW1", "partId": "btn-tact-6mm", "value": None}],
        "nets": [{"name": "LED_PWR", "pins": ["PSU1.+", "LM1.A"], "purpose": "feed to the module"},
                 {"name": "LED_K", "pins": ["LM1.K", "R1.1"], "purpose": "module to its limit"},
                 {"name": "DRN", "pins": ["R1.2", "Q1.D"], "purpose": "limit into the switch"},
                 {"name": "GATE", "pins": ["U1.D9", "Q1.G"], "purpose": "pin drives the gate"},
                 {"name": "BTN", "pins": ["U1.D2", "SW1.1"], "purpose": "button sense"},
                 {"name": "GND", "pins": ["U1.GND", "Q1.S", "SW1.2", "PSU1.-"], "purpose": "common return"}],
        "pin_modes": [{"pin": "D9", "mode": "dout", "purpose": "lamp switch"},
                      {"pin": "D2", "mode": "din_pullup", "purpose": "button"}],
        "firmware": FIRMWARE,
        "bringup": [{"step": "check polarity", "measure": "PSU1 + to -", "expect": "5 V"},
                    {"step": "press once", "measure": "voltage at Q1 drain", "expect": "drops near 0 V, module lit"},
                    {"step": "module current", "measure": "mV across R1 / 2.2", "expect": "about 440 mA"}],
        "rationale": "the module runs from its own 2 A feed through a 5 W limit and the MOSFET; the pin only drives the gate",
    }


@pytest.fixture()
def db(monkeypatch):
    monkeypatch.setenv("MONGODB_URI", "mongomock://lamp")
    forge._CONNECTED = set() if not hasattr(forge, "_CONNECTED") else forge._CONNECTED
    d = forge.connect()
    d.jobs.delete_many({}); d.actions.delete_many({}); d.learnings.delete_many({}); d.ideas.delete_many({})
    return d


def test_lamp_spec_without_lumens_is_refused(db):
    jid = session.start(db, "a desk lamp", user="demo")["jobId"]
    bad = {**LAMP_SPEC, "functional": [{"id": "F1", "text": "pressing the button toggles the lamp"}]}
    r = session.submit(db, jid, "goal_spec", bad)
    assert r["accepted"] and not r["passed"] and "lumen" in r["output"]
    r = session.submit(db, jid, "goal_spec", LAMP_SPEC, lesson="an illumination intent needs a lumen number")
    assert r["passed"]


def test_lamp_circuit_passes_and_weak_emitter_fails(db):
    jid = session.start(db, "a desk lamp", user="demo")["jobId"]
    assert session.submit(db, jid, "goal_spec", LAMP_SPEC)["passed"]
    assert session.submit(db, jid, "physics_calcs", PHYSICS)["passed"]

    weak = lamp_design(emitter="led-5mm-white", limiter=("res-tht", "220"))
    r = session.submit(db, jid, "electrical_bench", weak)
    assert r["accepted"] and not r["passed"] and "lm" in r["output"]

    r = session.submit(db, jid, "electrical_bench", lamp_design(),
                       lesson="a lamp needs the 3 W module on its own feed, not an indicator LED")
    assert r["passed"], r["output"]
    by_id = {c["id"]: c for c in r["checks"]}
    assert by_id["light_output"]["ok"]
    assert by_id["current"]["ok"] and "of its own feed" in by_id["current"]["detail"]
    lm1 = r["checks"] and by_id["leds"]["detail"]
    assert "LM1" in lm1


def test_quarter_watt_resistor_in_heavy_branch_is_refused(db):
    jid = session.start(db, "a desk lamp", user="demo")["jobId"]
    assert session.submit(db, jid, "goal_spec", LAMP_SPEC)["passed"]
    assert session.submit(db, jid, "physics_calcs", PHYSICS)["passed"]
    burner = lamp_design(limiter=("res-tht", "2.2"))         # 0.43 W into a 0.25 W part
    r = session.submit(db, jid, "electrical_bench", burner)
    assert r["accepted"] and not r["passed"] and "dissipate" in r["output"]


def test_unsourced_part_is_refused(db, tmp_path, monkeypatch):
    # strip the module's source of truth from the loaded catalogue -> the gate must refuse it
    import json, pathlib
    import forge.tray as tray
    src_root = pathlib.Path(__file__).resolve().parent.parent
    cat = json.loads((src_root / "catalogue" / "bench.json").read_text())
    for p in cat:
        if p["partId"] == "led-module-3w-white":
            p.pop("datasheet", None); p.pop("sources", None)
    real = tray.load_json
    monkeypatch.setattr(tray, "load_json", lambda rel: cat if rel == "catalogue/bench.json" else real(rel))

    jid = session.start(db, "a desk lamp", user="demo")["jobId"]
    assert session.submit(db, jid, "goal_spec", LAMP_SPEC)["passed"]
    assert session.submit(db, jid, "physics_calcs", PHYSICS)["passed"]
    r = session.submit(db, jid, "electrical_bench", lamp_design())
    assert r["accepted"] and not r["passed"] and "source of truth" in r["output"]
