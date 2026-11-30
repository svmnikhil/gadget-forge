"""The illumination promotions: a lamp spec must quantify light, and the electrical gate holds designs to it.
Promoted from shadow-review findings on the first live desk-light forge (job 6afd13f0...)."""
import os

import pytest

import forge
from forge import session

LAMP_SPEC = {
    "name": "Desk Lamp", "intent": "A desk lamp whose LED module lights the desk, toggled by its push button",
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
const unsigned long DEBOUNCE_MS = 30;
bool lampOn = false; int lastReading = HIGH; int stableLevel = HIGH; unsigned long lastChangeMs = 0;
void setup() { pinMode(PIN_LAMP, OUTPUT); pinMode(PIN_BTN, INPUT_PULLUP); digitalWrite(PIN_LAMP, LOW); }
void loop() {
  int reading = digitalRead(PIN_BTN);
  if (reading != lastReading) { lastChangeMs = millis(); lastReading = reading; }
  if (millis() - lastChangeMs >= DEBOUNCE_MS && reading != stableLevel) {
    stableLevel = reading;
    if (stableLevel == LOW) { lampOn = !lampOn; digitalWrite(PIN_LAMP, lampOn ? HIGH : LOW); }
  }
}
"""


def lamp_design(emitter="led-module-3w-white", limiter=("res-power-5w", "2.2")):
    return {
        "parts": [{"ref": "PSU1", "partId": "psu-5v-2a", "value": None},
                  {"ref": "F1", "partId": "ptc-fuse", "value": "1.1"},
                  {"ref": "LM1", "partId": emitter, "value": None},
                  {"ref": "R1", "partId": limiter[0], "value": limiter[1]},
                  {"ref": "Q1", "partId": "mosfet-irlz44n", "value": None},
                  {"ref": "SW1", "partId": "btn-tact-6mm", "value": None}],
        "nets": [{"name": "PWR_IN", "pins": ["PSU1.+", "F1.1"], "purpose": "feed through its fuse"},
                 {"name": "LED_PWR", "pins": ["F1.2", "LM1.A"], "purpose": "fused feed to the module"},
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
def db(monkeypatch, tmp_path):
    monkeypatch.setenv("IDEAS_REPO", str(tmp_path / "ideas-repo"))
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


def test_every_status_session_writes_is_legal_in_the_validator():
    # mongomock ignores validators, so this static check stands in for the real mongod:
    # the 'cancelled' vs 'cancel' mismatch 500'd every Discard click in production.
    import re, pathlib, copy
    from forge import migrations as M
    src = (pathlib.Path(__file__).resolve().parent.parent / "forge" / "session.py").read_text()
    written = set(re.findall(r'status="(\w+)"', src)) | set(re.findall(r"status='(\w+)'", src))
    v = copy.deepcopy(M.VALIDATORS["jobs"])  # apply v3 on top
    class _Fake:  # collMod capture
        def command(self, _c, _n, validator): self.v = validator
    f = _Fake(); M._v10_awaiting_choices(f)
    allowed = set(f.v["$jsonSchema"]["properties"]["status"]["enum"])
    gate_allowed = {"pending", "running", "verified", "failed"}
    job_statuses = written - gate_allowed
    assert job_statuses <= allowed | gate_allowed, job_statuses - allowed - gate_allowed


BATT_SPEC = {**LAMP_SPEC,
             "name": "Status Light", "intent": "A portable battery-powered status indicator toggled by its push button",
             "functional": [{"id": "F1", "text": "pressing the button toggles the indicator LED"}],
             "constraints": [{"id": "C1", "text": "runs from its own battery pack; USB is the alternative"},
                             {"id": "C2", "text": "parts cost under 25 dollars"}]}


def battery_feed(pack="bh-6aa", dest="U1.VIN", fused=True):
    parts = [{"ref": "BT1", "partId": pack, "value": None},
             {"ref": "SW1", "partId": "btn-tact-6mm", "value": None},
             {"ref": "D1", "partId": "led-5mm-red", "value": None},
             {"ref": "R1", "partId": "res-tht", "value": "220"}]
    nets = [{"name": "BTN", "pins": ["U1.D2", "SW1.1"], "purpose": "button"},
            {"name": "LED_DRV", "pins": ["U1.D9", "R1.1"], "purpose": "led"},
            {"name": "LED_A", "pins": ["R1.2", "D1.A"], "purpose": "led"},
            {"name": "GND", "pins": ["U1.GND", "SW1.2", "D1.K", "BT1.-"], "purpose": "return"}]
    if fused:
        parts.append({"ref": "F1", "partId": "ptc-fuse", "value": "0.5"})
        nets += [{"name": "PWR_IN", "pins": ["BT1.+", "F1.1"], "purpose": "pack through its fuse"},
                 {"name": "VIN", "pins": ["F1.2", dest], "purpose": "fused pack to the board"}]
    else:
        nets += [{"name": "VIN", "pins": ["BT1.+", dest], "purpose": "pack straight in"}]
    return {"parts": parts, "nets": nets,
            "pin_modes": [{"pin": "D9", "mode": "dout", "purpose": "led"}, {"pin": "D2", "mode": "din_pullup", "purpose": "button"}],
            "firmware": FIRMWARE, "bringup": [{"step": "s", "measure": "m", "expect": "e"}] * 3,
            "rationale": "battery-first portable build"}


BATT_PHYSICS = {**PHYSICS, "calcs_py": PHYSICS["calcs_py"].replace('"runtime_h": None', '"runtime_h": 4.6'),
                "assumptions_md": PHYSICS["assumptions_md"].replace("led_current_a = 0.44 A", "led_current_a = 0.44 A, runtime_h = 4.6 h")}


@pytest.mark.battery
def test_battery_pack_must_be_fused_and_land_on_vin(db):
    jid = session.start(db, "a portable lamp", user="demo")["jobId"]
    assert session.submit(db, jid, "goal_spec", BATT_SPEC)["passed"]
    r = session.submit(db, jid, "physics_calcs", PHYSICS)
    assert not r["passed"] and "the user chose battery power, but runtime_h is null" in r["output"]
    assert session.submit(db, jid, "physics_calcs", BATT_PHYSICS)["passed"], session._job(db, jid)
    r = session.submit(db, jid, "electrical_bench", battery_feed(fused=False))
    assert r["accepted"] and not r["passed"] and "PTC fuse" in r["output"]
    r = session.submit(db, jid, "electrical_bench", battery_feed(), lesson="every pack + lead runs through its fuse")
    assert r["passed"], r["output"]
    by_id = {c["id"]: c for c in r["checks"]}
    assert by_id["power_protection"]["ok"]


def test_six_volt_pack_on_the_5v_pin_is_refused(db):
    jid = session.start(db, "a portable lamp", user="demo")["jobId"]
    assert session.submit(db, jid, "goal_spec", BATT_SPEC)["passed"]
    assert session.submit(db, jid, "physics_calcs", PHYSICS)["passed"]
    r = session.submit(db, jid, "electrical_bench", battery_feed(dest="U1.5V"))
    assert r["accepted"] and not r["passed"] and "feed VIN instead" in r["output"]


def test_firmware_compiles_and_simulates_with_bounce(db, monkeypatch):
    # the real step-F path: avr-gcc shim compile + avr8js with injected contact bounce
    import shutil
    if not (shutil.which("avr-gcc") or shutil.which("arduino-cli")) or not shutil.which("node"):
        pytest.skip("firmware toolchain not installed")
    monkeypatch.delenv("GF_FW_OFF", raising=False)
    jid = session.start(db, "a desk lamp", user="demo")["jobId"]
    assert session.submit(db, jid, "goal_spec", LAMP_SPEC)["passed"]
    assert session.submit(db, jid, "physics_calcs", PHYSICS)["passed"]
    assert session.submit(db, jid, "electrical_bench", lamp_design())["passed"]
    r = session.submit(db, jid, "firmware_bench", {"firmware": FIRMWARE, "rationale": "test"})
    assert r["passed"], r["output"]
    by_id = {c["id"]: c for c in r["checks"]}
    assert by_id["fw_compile"]["ok"]
    assert by_id["fw_behaviour"]["ok"] and "bounce" in by_id["fw_behaviour"]["detail"]
    assert "simulated" in r["output"].lower()


def test_naive_edge_counting_firmware_fails_simulation(db, monkeypatch):
    import shutil
    if not (shutil.which("avr-gcc") or shutil.which("arduino-cli")) or not shutil.which("node"):
        pytest.skip("firmware toolchain not installed")
    monkeypatch.delenv("GF_FW_OFF", raising=False)
    naive = """const uint8_t PIN_LAMP = 9; const uint8_t PIN_BTN = 2;
bool on_ = false; int last = HIGH;
void setup() { pinMode(PIN_LAMP, OUTPUT); pinMode(PIN_BTN, INPUT_PULLUP); }
void loop() { int r = digitalRead(PIN_BTN); if (r != last && r == LOW) { on_ = !on_; digitalWrite(PIN_LAMP, on_); } last = r; }
"""
    jid = session.start(db, "a desk lamp", user="demo")["jobId"]
    assert session.submit(db, jid, "goal_spec", LAMP_SPEC)["passed"]
    assert session.submit(db, jid, "physics_calcs", PHYSICS)["passed"]
    assert session.submit(db, jid, "electrical_bench", lamp_design())["passed"]
    r = session.submit(db, jid, "firmware_bench", {"firmware": naive, "rationale": "test"})
    assert r["accepted"] and not r["passed"] and "bounce" in r["output"]
