"""A part the catalogue lacks is asked for, found by a separate reading session and checked by code."""
import copy

import pytest

import forge
from forge import parts, runner, session, tray

OLED = {
    "name": "OLED display 0.96 in SSD1306 I2C",
    "category": "display",
    "does": "shows text and small pictures, 128 by 64 pixels",
    "vendor": {"name": "Example Parts", "country": "CA", "url": "https://parts.example.ca/oled-096"},
    "price_cad": 7.5,
    "supply": {"v_min": 3.3, "v_max": 5.0, "typ_ma": 12, "max_ma": 25},
    "pins": [{"name": "GND", "function": "ground"}, {"name": "VCC", "function": "power"},
             {"name": "SCL", "function": "i2c_scl"}, {"name": "SDA", "function": "i2c_sda"}],
    "pitch_mm": 2.54,
    "size_mm": [27.3, 27.8, 4.3],
    "datasheet_url": "https://parts.example.ca/files/ssd1306.pdf",
    "constraints": {"supply_v": "3.3 to 5.0 V", "i2c_address": "0x3C", "max_current_mA": "25"},
    "interface": "display",
}

SPEC = {
    "name": "Message Light", "intent": "An indicator that shows a message on a small screen and blinks its indicator LED when the button is pressed",
    "use_context": "on a desk, one person presses the button; powered over USB",
    "functional": [{"id": "F1", "text": "pressing the button turns the indicator LED on"}],
    "constraints": [],
    "interfaces": [{"id": "I1", "kind": "press", "need": "press the button"},
                   {"id": "I2", "kind": "light", "need": "see the indicator"}],
    "acceptance": [{"name": "pressed", "switch": "on", "expect_led": "on"},
                   {"name": "released", "switch": "off", "expect_led": "off"}],
}
PHYSICS = {"calcs_py": 'import json\nprint(json.dumps({"led_current_a": 0.012, "power_w": 0.06, "runtime_h": None, "junction_temp_c": 30}))\n',
           "assumptions_md": "USB power, red LED at about 12 mA.\nResults: led_current_a = 0.012 A\n"}
SKETCH = ("#include <Wire.h>\nconst uint8_t PIN_LED = 9; const uint8_t PIN_BTN = 2;\n"
          "void setup() { Wire.begin(); pinMode(PIN_LED, OUTPUT); pinMode(PIN_BTN, INPUT_PULLUP); }\n"
          "void loop() { digitalWrite(PIN_LED, digitalRead(PIN_BTN) == LOW ? HIGH : LOW); }\n")


def design(pid, sda="A4", scl="A5", rail="5V"):
    return {"parts": [{"ref": "D1", "partId": "led-5mm-red", "value": None}, {"ref": "R1", "partId": "res-tht", "value": "270"},
                      {"ref": "SW1", "partId": "btn-tact-6mm", "value": None}, {"ref": "DS1", "partId": pid, "value": None}],
            "nets": [{"name": "LED_DRV", "pins": ["U1.D9", "R1.1"], "purpose": "pin to the limit"},
                     {"name": "LED_A", "pins": ["R1.2", "D1.A"], "purpose": "limit to the LED"},
                     {"name": "BTN", "pins": ["U1.D2", "SW1.1"], "purpose": "button sense"},
                     {"name": "VDISP", "pins": [f"U1.{rail}", "DS1.VCC"], "purpose": "screen supply"},
                     {"name": "SDA", "pins": [f"U1.{sda}", "DS1.SDA"], "purpose": "screen data"},
                     {"name": "SCL", "pins": [f"U1.{scl}", "DS1.SCL"], "purpose": "screen clock"},
                     {"name": "GND", "pins": ["U1.GND", "D1.K", "SW1.2", "DS1.GND"], "purpose": "common return"}],
            "pin_modes": [{"pin": "D9", "mode": "dout", "purpose": "indicator"}, {"pin": "D2", "mode": "din_pullup", "purpose": "button"},
                          {"pin": sda, "mode": "i2c" if sda == "A4" else "dout", "purpose": "screen data"},
                          {"pin": scl, "mode": "i2c", "purpose": "screen clock"}],
            "firmware": SKETCH,
            "bringup": [{"step": "power", "measure": "5V to GND", "expect": "5 V"},
                        {"step": "screen supply", "measure": "DS1 VCC to GND", "expect": "5 V"},
                        {"step": "press", "measure": "D1 anode", "expect": "LED lights"}],
            "rationale": "an indicator LED on its limit and a screen on the I2C pins"}


@pytest.fixture()
def db(monkeypatch, tmp_path):
    monkeypatch.setenv("IDEAS_REPO", str(tmp_path / "ideas-repo"))
    monkeypatch.setenv("MONGODB_URI", "mongomock://parts")
    monkeypatch.setattr(parts, "FETCHED", tmp_path / "fetched.json")
    monkeypatch.setattr(runner, "RUNS", tmp_path / "runs")
    d = forge.connect()
    for c in ("jobs", "actions", "learnings", "ideas", "part_requests", "messages", "runs"):
        d[c].delete_many({})
    return d


def _request(db, slug="idea", job_id=None):
    r = parts.need(db, "demo", slug, job_id, "a small screen that shows text", ["runs on 5 V", "readable at arm's length"])
    assert r["ok"]
    return r["requestId"]


def test_a_checked_record_enters_the_catalogue_as_unverified(db):
    rid = _request(db)
    r = parts.add(db, rid, OLED, tray.bench_parts())
    assert r["ok"], r
    p = tray.bench_parts()[r["partId"]]
    assert p["verified"] is False and p["datasheet"]["key_constraints"]["i2c_address"] == "0x3C"
    assert [x["at"] for x in p["pins"]] == [[[0, "same"]], [[1, "same"]], [[2, "same"]], [[3, "same"]]]
    assert db.part_requests.find_one({})["status"] == "filled"
    assert not parts.add(db, rid, OLED)["ok"]                      # one record per request


@pytest.mark.parametrize("change, word", [
    ({"datasheet_url": ""}, "datasheet"),
    ({"pitch_mm": 2.0}, "breadboard"),
    ({"supply": {"v_min": 9, "v_max": 12, "typ_ma": 10, "max_ma": 20}}, "5 V and 3.3 V"),
    ({"constraints": {"supply_v": "5 V"}}, "constraints"),
    ({"pins": OLED["pins"][:3]}, "I2C"),
    ({"does": "token hf_abcdefghijklmnopqrstuvwxyz012345"}, "credential"),
])
def test_a_bad_record_is_refused_and_nothing_is_saved(db, change, word):
    rid = _request(db)
    r = parts.add(db, rid, {**copy.deepcopy(OLED), **change}, tray.bench_parts())
    assert not r["ok"] and any(word in p for p in r["problems"]), r
    assert parts.load_fetched() == {} and db.part_requests.find_one({})["status"] == "open"


def test_a_fetched_part_never_replaces_a_tracked_one(db):
    rid = _request(db)
    r = parts.add(db, rid, {**OLED, "name": "bb 830"}, tray.bench_parts())      # would be fx-bb-830: allowed, distinct id
    assert r["ok"] and r["partId"] == "fx-bb-830" and tray.bench_parts()["bb-830"]["name"].startswith("Solderless")


def test_the_gate_wires_a_fetched_screen_and_refuses_it_on_the_wrong_pins(db):
    pid = parts.add(db, _request(db), OLED, tray.bench_parts())["partId"]
    jid = session.start(db, "a message screen with an indicator", user="demo")["jobId"]
    assert session.submit(db, jid, "goal_spec", SPEC)["passed"]
    assert session.submit(db, jid, "physics_calcs", PHYSICS)["passed"]
    brief = session.brief(db, jid)
    assert "forge_need_part" in brief["if_a_part_is_missing"]
    assert any(p["partId"] == pid and p["datasheet_constraints"] for p in brief["bench_parts"])

    r = session.submit(db, jid, "electrical_bench", design(pid, sda="D3"))
    by = {c["id"]: c for c in r["checks"]}
    assert not r["passed"] and not by["module_pins"]["ok"] and "SDA" in by["module_pins"]["detail"]

    r = session.submit(db, jid, "electrical_bench", design(pid), lesson="I2C data goes on the pin marked sda")
    assert r["passed"], r["output"]
    assert {c["id"]: c for c in r["checks"]}["module_pins"]["ok"]


def test_the_brief_reports_what_became_of_a_request(db):
    jid = session.start(db, "a message screen with an indicator", user="demo")["jobId"]
    session.submit(db, jid, "goal_spec", SPEC)
    session.submit(db, jid, "physics_calcs", PHYSICS)
    slug = session.status(db, jid)["slug"]
    rid = _request(db, slug, jid)
    parts.give_up(db, rid, "nothing in stock at 5 V")
    asked = session.brief(db, jid)["part_requests"]
    assert asked == [{"what": "a small screen that shows text", "status": "not_found", "reason": "nothing in stock at 5 V"}]


def test_after_a_turn_the_runner_fetches_and_wakes_the_forge(db):
    rid = _request(db, "plant")
    seen = []

    def launch(cmd, run_id):                                          # stands in for the reading session
        seen.append(cmd)
        parts.add(db, rid, OLED, tray.bench_parts())

    lines = runner.Runner(lambda: db, user="demo").fetch_parts(db, "plant", launch=launch)
    assert "fx-oled-display-0-96-in-ssd1306-i2c" in lines[0]
    woke = db.messages.find_one({"status": "queued"})
    assert woke["slug"] == "plant" and woke["role"] == "user" and "not the user" in woke["text"]
    cmd = seen[0]
    allowed = cmd[cmd.index("--allowedTools") + 1].split(",")
    denied = cmd[cmd.index("--disallowedTools") + 1].split(",")
    assert set(allowed) == {"mcp__gadgetforge__forge_add_part", "mcp__gadgetforge__forge_part_not_found", "WebSearch", "WebFetch"}
    assert {"Bash", "Edit", "Write", "mcp__gadgetforge__forge_submit"} <= set(denied)


def test_a_reading_session_that_answers_nothing_does_not_leave_the_forge_waiting(db):
    _request(db, "plant")
    lines = runner.Runner(lambda: db, user="demo").fetch_parts(db, "plant", launch=lambda cmd, run_id: None)
    assert lines[0].startswith("No part was found")
    assert db.part_requests.find_one({})["status"] == "not_found"


def test_the_forge_session_cannot_add_a_part_itself():
    cmd = runner.command("x", "cfg.json", claude="claude")
    denied = cmd[cmd.index("--disallowedTools") + 1].split(",")
    allowed = cmd[cmd.index("--allowedTools") + 1].split(",")
    assert "mcp__gadgetforge__forge_add_part" in denied and "mcp__gadgetforge__forge_need_part" in allowed
    assert "WebFetch" in denied and "WebSearch" in denied


def test_a_bus_pin_needs_the_wire_library_in_the_sketch(db):
    pid = parts.add(db, _request(db), OLED, tray.bench_parts())["partId"]
    jid = session.start(db, "a message screen with an indicator", user="demo")["jobId"]
    session.submit(db, jid, "goal_spec", SPEC)
    session.submit(db, jid, "physics_calcs", PHYSICS)
    d = design(pid)
    d["firmware"] = d["firmware"].replace("#include <Wire.h>\n", "").replace("Wire.begin(); ", "")
    assert session.submit(db, jid, "electrical_bench", d)["passed"]          # the wiring is sound
    r = session.submit(db, jid, "firmware_bench", {"firmware": d["firmware"], "rationale": "test"})
    assert not r["passed"] and "Wire library" in r["output"]


PROBE = {
    "name": "Capacitive soil moisture sensor SEN0193",
    "category": "sensor",
    "does": "gives a voltage that falls as the soil gets wetter",
    "vendor": {"name": "Example Parts", "country": "CA", "url": "https://parts.example.ca/sen0193"},
    "price_cad": 9.0,
    "supply": {"v_min": 3.3, "v_max": 5.5, "typ_ma": 5, "max_ma": 5},
    "pins": [{"name": "GND", "function": "ground"}, {"name": "VCC", "function": "power"}, {"name": "AOUT", "function": "analog_out"}],
    "pitch_mm": 2.0,
    "size_mm": [98, 23, None],
    "datasheet_url": "https://parts.example.ca/files/sen0193.pdf",
    "constraints": {"supply_v": "3.3 to 5.5 V", "output_v": "0 to 3.0 V"},
    "interface": None,
}
CABLE = {"name": "PH2.0 to DuPont male cable FIT0897", "url": "https://parts.example.ca/fit0897", "price_cad": 2.5}


def test_a_part_with_another_connector_is_taken_with_its_cable_and_an_unpublished_height(db):
    r = parts.add(db, _request(db), PROBE, tray.bench_parts())
    assert not r["ok"] and "adapter" in r["problems"][0]                   # 2.0 mm pitch and no cable named
    r = parts.add(db, _request(db), {**PROBE, "adapter": CABLE}, tray.bench_parts())
    assert r["ok"], r
    p = tray.bench_parts()[r["partId"]]
    assert p["unitCost1"] == 11.5 and "FIT0897" in p["note"] and "height is not published" in p["note"]
    assert "mech" not in p and p["dims"]["l"] is None and p["footprint_mm"] == [98, 23]
    from forge import shell_layout
    with pytest.raises(shell_layout.LayoutRefused):                         # a body is not designed around a guessed size
        shell_layout._checked_one(1, p)


def test_length_and_width_are_still_required(db):
    r = parts.add(db, _request(db), {**PROBE, "adapter": CABLE, "size_mm": [98, None, None]}, tray.bench_parts())
    assert not r["ok"] and "size_mm" in r["problems"][0]


def test_the_parts_budget_comes_from_the_goal_spec(db):
    from forge.gates_electrical import parts_budget
    assert parts_budget({"constraints": [{"id": "C1", "text": "Parts cost under $45, not counting the board"}]}) == 45
    assert parts_budget({"constraints": [{"id": "C1", "text": "a budget of 40 dollars for parts"}]}) == 40
    assert parts_budget({"constraints": [{"id": "C1", "text": "runs for 24 hours"}], "functional": [{"id": "F1", "text": "shows 3 faces"}]}) is None
    pid = parts.add(db, _request(db), {**OLED, "price_cad": 30.0}, tray.bench_parts())["partId"]

    def wire(spec):
        jid = session.start(db, "a message screen with an indicator", user="demo")["jobId"]
        assert session.submit(db, jid, "goal_spec", spec)["passed"]
        assert session.submit(db, jid, "physics_calcs", PHYSICS)["passed"]
        return session.submit(db, jid, "electrical_bench", design(pid))

    r = wire(SPEC)                                                          # no budget stated: the default limit, and it says so
    assert not r["passed"] and "states no parts budget" in r["output"]
    r = wire({**SPEC, "constraints": [{"id": "C1", "text": "parts cost under $45"}]})
    assert r["passed"], r["output"]
    r = wire({**SPEC, "constraints": [{"id": "C1", "text": "parts cost under $20"}]})
    assert not r["passed"] and "budget the goal spec states" in r["output"]


def test_no_session_gadget_forge_starts_can_read_the_folder_it_runs_in():
    crew = runner.command("x", "cfg.json", claude="claude")
    reader = runner.reader_command("x", "cfg.json", claude="claude")
    user = runner.test_user_command("x", "cfg.json", claude="claude")
    for cmd in (crew, reader, user):
        denied = set(cmd[cmd.index("--disallowedTools") + 1].split(","))
        assert {"Read", "Glob", "Grep", "Bash", "Edit", "Write"} <= denied
