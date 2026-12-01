"""Dry run of the whole flow against an in-memory Mongo and a temporary ideas repository. Scripted
designs stand in for Claude: start -> brief -> submit -> retry with a lesson -> land on main -> change -> merge."""
import json
from pathlib import Path

import mongomock
import pytest
from forge import gitops, ledger, plan, session, views

PROMPT = "A simple flashlight with a toggle button to click ON/OFF. 500 lumens."
NETLIST = '''Components (5):
  BAT1: 18650 (Battery:BatteryHolder_Keystone_1042_1x18650)
  D1: XP-L (LED_SMD:LED_Cree-XP)
  F1: 2A (Fuse:Fuse_1812_4532Metric)
  SW1: Latching (Button_Switch_THT:SW_PUSH_6mm)
  U1: Driver (Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical)

Nets (6):
  /BAT+: BAT1/1, F1/1
  /FUSE_OUT: F1/2, SW1/1
  /GND: BAT1/2, U1/2
  /LED+: D1/2, U1/3
  /LED-: D1/1, U1/4
  /SW_OUT: SW1/2, U1/1
'''
CALCS = 'import json\nprint(json.dumps({"led_current_a":1.4,"power_w":4.3,"runtime_h":2.0,"junction_temp_c":85}))\n'


SPEC = {"name": "Desk light", "intent": "A desk indicator light toggled by its push button",
        "use_context": "sits on a desk; one person presses the button",
        "functional": [{"id": "F1", "text": "pressing the button toggles the LED"}],
        "constraints": [{"id": "C1", "text": "parts cost under 25 dollars"}],
        "interfaces": [{"id": "I1", "kind": "press", "need": "press the button"},
                       {"id": "I2", "kind": "light", "need": "see the LED"}],
        "acceptance": [{"name": "pressed", "switch": "on", "expect_led": "on"},
                       {"name": "released", "switch": "off", "expect_led": "off"}]}

PHYSICS = {"calcs_py": 'import json\nprint(json.dumps({"led_current_a": 0.008, "power_w": 0.04, "runtime_h": None, "junction_temp_c": 30}))\n',
           "assumptions_md": "USB powered desk light.\nResults: led_current_a = 0.008 A\n"}


BENCH_FW = ("const uint8_t LED = 9; const uint8_t BTN = 2; const unsigned long DB = 30;\n"
            "bool on_ = false; int lastR = HIGH; int stable = HIGH; unsigned long tEdge = 0;\n"
            "void setup(){ pinMode(LED, OUTPUT); pinMode(BTN, INPUT_PULLUP); digitalWrite(LED, LOW); }\n"
            "void loop(){ int r = digitalRead(BTN);\n"
            "  if (r != lastR) { tEdge = millis(); lastR = r; }\n"
            "  if (millis() - tEdge >= DB && r != stable) { stable = r;\n"
            "    if (stable == LOW) { on_ = !on_; digitalWrite(LED, on_ ? HIGH : LOW); } } }\n")


def bench_design(resistor="220"):
    return {"boardId": "board-nano", "breadboardId": "bb-400",
            "parts": [{"ref": "R1", "partId": "res-tht", "value": resistor}, {"ref": "D1", "partId": "led-5mm-white"},
                      {"ref": "SW1", "partId": "btn-tact-6mm"}],
            "nets": [{"name": "LED_DRV", "pins": ["U1.D9", "R1.1"], "purpose": "drive"},
                     {"name": "LED_A", "pins": ["R1.2", "D1.A"], "purpose": "limited current"},
                     {"name": "GND", "pins": ["U1.GND", "D1.K", "SW1.2"], "purpose": "return"},
                     {"name": "BTN", "pins": ["U1.D2", "SW1.1"], "purpose": "button"}],
            "pin_modes": [{"pin": "D9", "mode": "dout", "purpose": "LED"}, {"pin": "D2", "mode": "din_pullup", "purpose": "button"}],
            "bringup": [{"step": "power up", "measure": "5V to GND", "expect": "about 5 V"}, {"step": "press once", "measure": "voltage at D9", "expect": "near 5 V, LED lit"}, {"step": "press again", "measure": "voltage at D9", "expect": "near 0 V, LED off"}], "rationale": "test"}


COVER = {"clearance_mm": 3.0,
         "apertures": [{"ref": "SW1", "treatment": "hole", "diameter_mm": 20},
                       {"ref": "D1", "treatment": "window", "diameter_mm": None}],
         "rationale": "low cover and a wide button hole so both stay reachable through the recess"}


def bench_submission(resistor="220"):
    d = bench_design(resistor)
    for k in ("boardId", "breadboardId"):
        d.pop(k)
    return {**d, "firmware": BENCH_FW, "rationale": "a button on a pull-up input toggles an LED through a series resistor"}


def spread_for_cover(db, jid):
    """The old flat cover cuts a wide finger hole: its tests keep the light away from the button."""
    job = session._job(db, jid)
    p5 = gitops.design_dir(job["createdBy"], job["ideaSlug"]) / "phase-5"
    p5.mkdir(parents=True, exist_ok=True)
    (p5 / "layout.json").write_text(json.dumps({"wishes": {"D1": {"to": "far_end"}}}))
    gitops.commit("test: the light goes to the far end", only=[p5])           # as forge_layout would save it


def cover_gate(db, jid, design):
    """No job plans the mechanical stage now: write the cover and run its gate directly. -> (passed, output, design dir)"""
    from forge import gates
    job = session._job(db, jid)
    ddir = gitops.design_dir(job["createdBy"], job["ideaSlug"])
    try:
        session._write_cover(session.CoverDesign.model_validate(design), ddir, lambda *a, **k: None, job, db)
    except Exception as e:
        return False, f"could not build the artefacts: {type(e).__name__}: {e}", ddir
    passed, output, _ = gates.gate_mechanical_bench(ddir)
    return passed, output, ddir


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("IDEAS_REPO", str(tmp_path / "ideas-repo"))
    monkeypatch.delenv("KICAD_VERSION_CMD", raising=False)
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    db = mongomock.MongoClient().forge
    db.settings.insert_one({"_id": "nikhil", "boardId": "board-nano", "breadboardId": "bb-400"})
    return db


def test_plan_validator_enforces_v1_rule():
    ok, rejected = plan.validate_plan({"electrical_drc": [
        {"kind": "tool_call", "tool": "add_schematic_component", "partId": "sw-latch-8mm"},
        {"kind": "tool_call", "tool": "add_schematic_component", "partId": "mcu-attiny85"},
        {"kind": "tool_call", "tool": "delete_everything"}]})
    assert len(ok["electrical_drc"]) == 1
    assert [r["reason"] for r in rejected] == ["part mcu-attiny85 violates the V1 rule",
                                               "tool delete_everything not on the electrical_drc allowlist"]


def wire_then_code(db, jid, design, lesson=None):
    """Tesla's wiring gate, Linus's firmware gate with the sketch the design carries, then Archie's body."""
    from bodyhelp import body_submission
    r = session.submit(db, jid, "electrical_bench", design, lesson)
    if r.get("passed"):
        r = session.submit(db, jid, "firmware_bench", {"firmware": design["firmware"], "rationale": "test"})
    if r.get("passed"):
        r = session.submit(db, jid, "body_bench", body_submission())
    if r.get("passed"):
        from bodyhelp import acceptance
        assert r["state"] == "review_pending"
        db.messages.delete_many({"source": "system", "status": "queued"})          # the reviewer's wake-up
        r = session.submit(db, jid, "acceptance", acceptance(db, jid))
    return r


def test_new_idea_retries_with_a_lesson_then_lands_on_main(env):
    db = env
    job = session.start(db, PROMPT, "nikhil")
    assert job["kind"] == "new" and job["gates"] == ["design_choices", "goal_spec", "physics_calcs", "electrical_bench", "firmware_bench", "body_bench", "acceptance"]
    jid = job["jobId"]
    assert db.actions.count_documents({"jobId": db.jobs.find_one()["_id"], "status": "pending"}) == 24   # planned up front

    b = session.brief(db, jid)
    assert b["state"] == "design" and b["gate"] == "goal_spec" and "acceptance" in b["submit_schema"]["properties"]
    wrong = session.submit(db, jid, "electrical_bench", bench_submission())            # out of order is refused
    assert not wrong["accepted"]
    bad_spec = {**SPEC, "acceptance": [{"name": "pressed", "switch": "on", "expect_led": "on"}]}
    r = session.submit(db, jid, "goal_spec", bad_spec)                                 # never turns off
    assert r["accepted"] and not r["passed"] and "off" in r["output"]
    r = session.submit(db, jid, "goal_spec", SPEC)
    assert r["passed"] and r["next_gate"] == "physics_calcs" and r["shadow_review"]["rubric"]
    b = session.brief(db, jid)
    assert b["gate"] == "physics_calcs" and b["goal_spec"]["intent"].startswith("A desk indicator")
    r = session.submit(db, jid, "physics_calcs", PHYSICS)
    assert r["passed"] and r["next_gate"] == "electrical_bench"

    b = session.brief(db, jid)
    assert b["gate"] == "electrical_bench" and b["board"]["name"].startswith("Arduino Nano") and b["behaviour_to_implement"]
    assert any(p["partId"] == "res-tht" for p in b["bench_parts"])
    r = session.submit(db, jid, "electrical_bench", bench_submission("1"))             # LED with no real current limiting
    assert r["accepted"] and not r["passed"] and "series resistor" in r["output"] and r["attempts_left"] == 3
    assert any(not c["ok"] for c in r["checks"])
    b = session.brief(db, jid)
    assert b["attempt"] == 2 and "series resistor" in b["previous_failure"]
    r = session.submit(db, jid, "electrical_bench", bench_submission(), lesson="Size the LED resistor from (5 V - Vf) / I.")
    assert r["passed"] and r["next_gate"] == "firmware_bench"
    b = session.brief(db, jid)
    assert b["role"] == "Linus" and b["role_instructions"].startswith("# Linus") and b["behaviour_to_implement"]
    assert {p["pin"] for p in b["pins"]} == {"D9", "D2"} and "firmware" in b["submit_schema"]["properties"]
    r = session.submit(db, jid, "firmware_bench", {"firmware": "void setup() {}", "rationale": "nothing yet"})
    assert r["accepted"] and not r["passed"] and "loop()" in r["output"] and any(not c["ok"] for c in r["checks"])
    r = session.submit(db, jid, "firmware_bench", {"firmware": BENCH_FW, "rationale": "toggles on a debounced press"},
                       lesson="A sketch needs setup and loop and must use every wired pin.")
    assert r["passed"] and r["next_gate"] == "body_bench"
    from bodyhelp import body_submission
    b = session.brief(db, jid)
    assert b["role"] == "Archie" and b["role_instructions"].startswith("# Archie") and "Solidcraft" in b["task"]
    assert b["needs_an_opening"]["U1"] and b["work_folder"] and b["the_build"]["breadboard"]["length_mm"]
    r = session.submit(db, jid, "body_bench", body_submission(solid=True))
    assert r["accepted"] and not r["passed"] and "not a block" in r["output"]
    r = session.submit(db, jid, "body_bench", body_submission(openings=()))
    assert not r["passed"] and "U1 has no opening" in r["output"]
    r = session.submit(db, jid, "body_bench", body_submission(length=60))
    assert not r["passed"] and "large enough for the breadboard" in r["output"]
    r = session.submit(db, jid, "body_bench", body_submission(), lesson="The body is a shell with an opening for the USB cable.")
    assert r["passed"] and r["state"] == "review_pending", r["output"]
    assert "Solidcraft is not installed" in r["output"]                                # tests run without the CAD program
    from bodyhelp import acceptance
    r = session.submit(db, jid, "acceptance", acceptance(db, jid))                     # Steve's review, then it lands
    assert r["passed"] and r["state"] == "done" and r["commit"], r["output"]
    assert "cover" not in json.dumps(views.summary(db, session._job(db, jid))["notProven"])

    j = db.jobs.find_one()
    assert j["status"] == "done" and [g["status"] for g in j["gates"]] == ["verified"] * 7
    assert db.ideas.find_one({"slug": j["ideaSlug"]})["mainSha"] == r["commit"]
    assert (gitops.repo() / "ideas" / "nikhil" / j["ideaSlug"] / "phase-5" / "connections.json").exists()
    p6 = gitops.repo() / "ideas" / "nikhil" / j["ideaSlug"] / "phase-6"
    assert (p6 / "body.sc").exists() and (p6 / "base.stl").exists() and json.loads((p6 / "body.json").read_text())["printerId"]
    assert not session.submit(db, jid, "mechanical_bench", COVER)["accepted"]
    dead = list(db.actions.find({"jobId": j["_id"], "superseded": True}))
    assert dead and all(d["status"] == "sent" for d in dead)                            # the failed try's rows never turn verified
    assert db.learnings.find_one({"kind": "lesson"})["text"].startswith("Size the LED resistor")
    assert db.actions.find_one({"jobId": j["_id"], "label": "lesson learned"})
    assert session.brief(db, jid)["state"] == "done"

    # a later job on the same gate is briefed with the lesson
    other = session.start(db, "A night light", "nikhil")
    session.submit(db, other["jobId"], "goal_spec", SPEC)
    session.submit(db, other["jobId"], "physics_calcs", PHYSICS)
    assert "Size the LED resistor" in session.brief(db, other["jobId"])["lessons"][0]


def run_to_electrical(db, jid):
    session.submit(db, jid, "goal_spec", SPEC)
    session.submit(db, jid, "physics_calcs", PHYSICS)


def test_a_change_to_an_existing_idea_lands_as_its_next_version(env):
    db = env
    first = session.start(db, PROMPT, "nikhil")
    run_to_electrical(db, first["jobId"])
    wire_then_code(db, first["jobId"], bench_submission())
    change = session.start(db, "Use a 330 ohm resistor", "nikhil", slug=first["slug"])
    assert change["kind"] == "evolve" and change["gates"] == ["goal_spec", "physics_calcs", "electrical_bench", "firmware_bench", "body_bench", "acceptance"]
    jid = change["jobId"]
    assert db.actions.count_documents({"jobId": ledger_id(jid), "status": "pending"}) == 24
    main_before = db.ideas.find_one({"slug": first["slug"]})["mainSha"]
    run_to_electrical(db, jid)
    r = wire_then_code(db, jid, bench_submission("330"))
    assert r["passed"] and r["state"] == "done" and r["commit"] != main_before
    idea = db.ideas.find_one({"slug": first["slug"]})
    assert idea["version"] == 2 and idea["versions"][1]["kind"] == "evolve"
    design = json.loads((gitops.repo() / "ideas" / "nikhil" / first["slug"] / "phase-5" / "design.json").read_text())
    assert design["parts"][0]["value"] == "330"


def test_a_change_left_waiting_for_the_retired_merge_review_lands(env):
    db = env
    first = session.start(db, PROMPT, "nikhil")
    run_to_electrical(db, first["jobId"])
    wire_then_code(db, first["jobId"], bench_submission())
    change = session.start(db, "Use a 330 ohm resistor", "nikhil", slug=first["slug"])
    jid = ledger_id(change["jobId"])
    run_to_electrical(db, change["jobId"])
    wire_then_code(db, change["jobId"], bench_submission("330"))
    # as it was planned before: a human gate at the end, and the job parked waiting for it
    db.jobs.update_one({"_id": jid}, {"$push": {"gates": {"gateId": "merge_review", "check": "human", "status": "pending", "dependsOn": []}},
                                      "$set": {"status": "awaiting_merge"}})
    db.ideas.update_one({"slug": first["slug"]}, {"$set": {"version": 1}, "$pop": {"versions": 1}})
    assert len(session.land_waiting(db)) == 1
    assert db.jobs.find_one({"_id": jid})["status"] == "done" and db.ideas.find_one({"slug": first["slug"]})["version"] == 2


def test_a_stopped_session_picks_up_where_it_left_off(env):
    db = env
    jid = session.start(db, PROMPT, "nikhil")["jobId"]
    run_to_electrical(db, jid)
    # Claude's session ends here. A new session only knows the job id.
    b = session.brief(db, jid)
    assert b["gate"] == "electrical_bench" and b["attempt"] == 1                        # Physics is not asked for again
    assert session.status(db, jid)["gates"][0]["status"] == "verified"


def test_gate_gives_up_after_four_failures_and_cancel_stops_a_job(env):
    db = env
    jid = session.start(db, PROMPT, "nikhil")["jobId"]
    run_to_electrical(db, jid)
    for i in range(4):
        r = session.submit(db, jid, "electrical_bench", bench_submission("1"))
    assert r["state"] == "failed" and session.brief(db, jid)["state"] == "failed"
    assert not session.submit(db, jid, "electrical_bench", bench_submission())["accepted"]
    other = session.start(db, "Another", "nikhil")["jobId"]
    assert session.cancel(db, other)["cancelled"] and session.brief(db, other)["state"] == "cancelled"


def test_a_malformed_submission_fails_the_gate_with_a_readable_reason(env):
    db = env
    jid = session.start(db, PROMPT, "nikhil")["jobId"]
    r = session.submit(db, jid, "goal_spec", {"intent": "x"})
    assert r["accepted"] and not r["passed"] and "schema" in r["output"] and "acceptance" in r["output"]


def test_a_catalogue_change_reopens_only_the_gates_that_depend_on_it(env, monkeypatch):
    db = env
    jid = session.start(db, PROMPT, "nikhil")["jobId"]
    run_to_electrical(db, jid)
    session.submit(db, jid, "electrical_bench", bench_submission())
    from forge import hashes
    monkeypatch.setattr(hashes, "catalogue_hash", lambda: "a-part-changed")
    db.jobs.update_one({}, {"$set": {"status": "running"}})                              # re-opened for verification
    b = session.brief(db, jid)
    assert b["gate"] == "electrical_bench"                                              # Physics does not depend on the catalogue


def test_simulation_catches_a_circuit_that_passes_erc_but_does_the_wrong_thing(tmp_path):
    from forge import gates
    (tmp_path / "phase-3").mkdir(); (tmp_path / "phase-5").mkdir()
    (tmp_path / "phase-3" / "behaviour.json").write_text(json.dumps(
        [{"name": "on", "switch": "on", "expect_led": "on"}, {"name": "off", "switch": "off", "expect_led": "off"}]))
    d = tmp_path / "phase-5"
    for f in ["x.kicad_sch", "schematic.pdf"]:
        (d / f).write_text("x")
    (d / "bom.json").write_text(json.dumps([{"partId": "led-xpl-hi", "qty": 1}]))
    (d / "netlist.txt").write_text(NETLIST)
    assert gates.gate_electrical(tmp_path, {"errors": []})[0]
    reversed_led = NETLIST.replace("/LED+: D1/2, U1/3", "/LED+: D1/1, U1/3").replace("/LED-: D1/1, U1/4", "/LED-: D1/2, U1/4")
    (d / "netlist.txt").write_text(reversed_led)
    ok, out, _ = gates.gate_electrical(tmp_path, {"errors": []})
    assert not ok and "LED expected on, simulated off" in out


def test_wall_powered_needs_no_runtime(tmp_path):
    from forge.gates import gate_physics
    d = tmp_path / "phase-3"; d.mkdir()
    (d / "calcs.py").write_text('import json\nprint(json.dumps({"led_current_a":0.02,"power_w":0.1,"runtime_h":None,"junction_temp_c":40}))\n')
    (d / "assumptions.md").write_text("USB powered.\nResults: led_current_a = 0.02 A\n")
    (d / "behaviour.json").write_text('[{"name":"a","expect_led":"on"},{"name":"b","expect_led":"off"}]')
    ok, out, _ = gate_physics(tmp_path)
    assert ok, out


def test_tray_library_manifest_matches_standard():
    """The committed library was generated from the current standard and catalogue."""
    from forge import tray
    m = json.loads((tray.ROOT / "library" / "trays" / "manifest.json").read_text())
    assert m["standard"] == tray.STANDARD and m["pitch_mm"] == tray.PITCH
    ids = {p["pieceId"] for p in m["pieces"]}
    for part in tray.bench_parts().values():
        if part["category"] == "breadboard":
            assert f"tray-{part['partId']}" in ids
            pc = next(p for p in m["pieces"] if p["pieceId"] == f"tray-{part['partId']}")
            assert pc["pocket"][0] > part["mech"]["bbox"][0] and pc["pocket"][1] > part["mech"]["bbox"][1]
            assert all(abs(s / tray.MODULE - round(s / tray.MODULE)) < 1e-6 for s in pc["size"])
    for p in m["pieces"]:
        assert (tray.ROOT / "library" / "trays" / f"{p['pieceId']}.stl").stat().st_size > 1000


def test_tray_pieces_mate_and_seat():
    build123d = pytest.importorskip("build123d")
    from forge import tray
    printer, cat = tray.printers()["generic-220"], tray.bench_parts()
    c = printer["fit_clearance_mm"]
    a_spec, b_spec = tray.spec_for(cat["bb-170"], c), tray.plate_spec(3, 3)
    a, b = tray.build(a_spec, c), tray.build(b_spec, c)
    assert tray.check(a_spec, a, printer, cat) == [] and tray.check(b_spec, b, printer, cat) == []
    assert tray.check_pair(a_spec, a, b_spec, b) == [] and tray.check_pair(b_spec, b, a_spec, a) == []
    tight = tray.spec_for(cat["bb-170"], c)
    tight["pocket"] = [40.0, 30.0]                       # a pocket smaller than the breadboard must be caught
    assert any("pocket" in p or "collides" in p for p in tray.check(tight, tray.build(tight), printer, cat))


def test_bench_suggestion_for_a_pins_down_board():
    from forge import tray
    s = tray.suggest("board-nano", "bb-400")
    assert s["pieces"][0] == "tray-bb-400" and "tray-board-nano" not in s["pieces"] and s["notes"]


def _bench_gate(design, tmp_path, mutate_conn=None):
    from forge import bench, gates
    d = tmp_path / "phase-5"
    (d / "firmware").mkdir(parents=True, exist_ok=True)
    board, bb, cat = bench.load_board(design["boardId"], design["breadboardId"])
    conn, _ = bench.place(design, board, bb, cat)
    if mutate_conn:
        mutate_conn(conn)
    (d / "design.json").write_text(json.dumps(design))
    (d / "connections.json").write_text(json.dumps(conn))
    (d / "firmware" / "firmware.ino").write_text(BENCH_FW)
    (d / "bom.json").write_text("[]")
    return gates.gate_electrical_bench(tmp_path)


def test_bench_gate_passes_a_sound_design_and_names_each_fault(tmp_path):
    from forge import gates
    ok, out, _ = _bench_gate(bench_design(), tmp_path)
    assert ok, out
    checks = json.loads((tmp_path / "phase-5" / "checks.json").read_text())
    assert all(c["ok"] for c in checks["checks"]) and "firmware" not in {c["id"] for c in checks["checks"]}
    ok, out, _ = gates.gate_firmware_bench(tmp_path)                         # the sketch is judged at its own gate
    assert ok, out
    fw = json.loads((tmp_path / "phase-5" / "firmware" / "checks.json").read_text())
    assert fw["checks"][0]["id"] == "firmware" and fw["not_checked"]         # not compiled in this test: said so

    ok, out, _ = _bench_gate(bench_design("1"), tmp_path)                    # LED with no real series resistance
    assert not ok and "mA" in out and "series resistor" in out

    d = bench_design(); d["pin_modes"][1]["mode"] = "din"                    # button input with no pull-up
    ok, out, _ = _bench_gate(d, tmp_path)
    assert not ok and "floats" in out

    d = bench_design(); d["nets"][1]["pins"] = ["R1.2", "D1.K"]; d["nets"][2]["pins"] = ["U1.GND", "D1.A", "SW1.2"]
    ok, out, _ = _bench_gate(d, tmp_path)                                    # LED the wrong way round
    assert not ok and "never lights" in out

    d = bench_design(); d["pin_modes"][0] = {"pin": "A6", "mode": "dout", "purpose": "x"}; d["nets"][0]["pins"] = ["U1.A6", "R1.1"]
    ok, out, _ = _bench_gate(d, tmp_path)                                    # a pin that cannot drive
    assert not ok and "A6 cannot be used as dout" in out

    d = bench_design(); d["nets"].append({"name": "OOPS", "pins": ["U1.5V", "U1.GND"], "purpose": "x"})
    ok, out, _ = _bench_gate(d, tmp_path)
    assert not ok                                                            # GND in two nets, i.e. a supply short

    ok, out, _ = _bench_gate(bench_design(), tmp_path, mutate_conn=lambda c: c["wires"].pop(0))
    assert not ok and "not wired" in out                                     # the wiring file must match the design

    def cross(c):
        c["wires"].append({"id": "WX", "from": "b12", "to": "b14", "net": "x", "colour": "#000"})
    ok, out, _ = _bench_gate(bench_design(), tmp_path, mutate_conn=cross)    # a stray jumper from 5V to GND
    assert not ok and "joins pins" in out


def test_cover_gate_rejects_an_unknown_part_and_a_tampered_record(env):
    db = env
    jid = session.start(db, PROMPT, "nikhil")["jobId"]
    spread_for_cover(db, jid)
    run_to_electrical(db, jid)
    session.submit(db, jid, "electrical_bench", bench_submission())
    ok, out, _ = cover_gate(db, jid, {**COVER, "apertures": COVER["apertures"] + [{"ref": "R9", "treatment": "hole", "diameter_mm": None}]})
    assert not ok and "R9" in out
    bad_cover = {**COVER, "apertures": [{"ref": "SW1", "treatment": "none", "diameter_mm": None},
                                        {"ref": "D1", "treatment": "window", "diameter_mm": None}]}
    ok, out, _ = cover_gate(db, jid, bad_cover)                    # the button sealed under the cover
    assert not ok and "usable" in out
    ok, out, ddir = cover_gate(db, jid, COVER)
    assert ok, out
    f = ddir / "phase-6" / "cover.json"
    meta = json.loads(f.read_text())
    assert meta["route"] == "custom" and (ddir / "phase-6" / "cover.stl").stat().st_size > 10000
    meta["volume_cm3"] = 1.0                                       # the record no longer matches the solid
    f.write_text(json.dumps(meta))
    from forge import gates
    ok, out, _ = gates.gate_mechanical_bench(f.parent.parent)
    assert not ok and "differs" in out


def ledger_id(jid):
    from bson import ObjectId
    return ObjectId(str(jid))


def test_local_db_defaults_and_migrations_shape(monkeypatch):
    import forge
    from forge import localdb, migrations
    monkeypatch.delenv("MONGODB_URI", raising=False)
    assert forge.db_uri() == localdb.URI and localdb.is_local(forge.db_uri())
    assert not localdb.is_local("mongodb+srv://u:p@cluster.mongodb.net")
    monkeypatch.setattr(localdb.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(localdb.platform, "machine", lambda: "arm64")
    assert localdb._tarball() == f"https://fastdl.mongodb.org/osx/mongodb-macos-arm64-{localdb.MONGOD_VERSION}.tgz"
    versions = [v for v, _, _ in migrations.MIGRATIONS]
    assert versions == sorted(versions) and migrations.SCHEMA_VERSION == versions[-1]


def test_migrations_apply_once_and_record(monkeypatch):
    from unittest.mock import MagicMock
    from forge import migrations
    db = MagicMock()
    db.meta.find_one.return_value = None
    db.list_collection_names.return_value = []
    applied = []
    monkeypatch.setattr(migrations, "MIGRATIONS", [(1, "t", lambda d: applied.append(1))])
    monkeypatch.setattr(migrations, "SCHEMA_VERSION", 1)
    assert migrations.ensure(db) == 1 and applied == [1]
    db.meta.update_one.assert_called_once()
    db.meta.find_one.return_value = {"_id": "schema", "version": 1}
    applied.clear()
    assert migrations.ensure(db) == 1 and applied == []


def test_shadow_review_records_and_never_blocks(env):
    db = env
    jid = session.start(db, PROMPT, "nikhil")["jobId"]
    run_to_electrical(db, jid)
    bad = session.review(db, jid, "electrical_bench", "concerns", [])                  # not a verified gate yet
    assert not bad["recorded"]
    finding = {"severity": "blocking", "category": "function", "claim": "runtime_h is null yet the spec never says USB",
               "evidence": "assumptions.md", "proposed_check": "spec power source must match physics supply"}
    r = session.review(db, jid, "physics_calcs", "concerns", [finding], notes="shadow pass")
    assert r["recorded"] and r["blocking"] == 1
    assert not session.review(db, jid, "physics_calcs", "concerns", [])["recorded"]    # concerns need findings
    assert db.reviews.find_one({"gateId": "physics_calcs"})["findings"][0]["claim"].startswith("runtime_h")
    assert db.actions.find_one({"kind": "review", "gateId": "physics_calcs"})["status"] == "verified"
    assert session.brief(db, jid)["gate"] == "electrical_bench"                        # nothing blocked

    ev = session.evidence(db, jid, "physics_calcs")
    assert ev["calcs_py"] and ev["gate_output"].startswith("ok") and ev["goal_spec"]
    ev = session.evidence(db, jid, "goal_spec")
    assert ev["idea"].startswith("A simple flashlight") or "flashlight" in ev["idea"]


def test_cover_write_produces_reviewer_renders(env):
    db = env
    jid = session.start(db, PROMPT, "nikhil")["jobId"]
    spread_for_cover(db, jid)
    run_to_electrical(db, jid)
    session.submit(db, jid, "electrical_bench", bench_submission())
    ok, out, _ = cover_gate(db, jid, COVER)
    assert ok, out
    ev = session.evidence(db, jid, "mechanical_bench")
    assert len(ev["renders"]) == 4 and all(Path(f).stat().st_size > 5000 for f in ev["renders"])


def test_a_crowded_half_size_board_is_packed_instead_of_refused():
    from forge import bench
    board, bb, cat = bench.load_board("board-nano", "bb-400")
    design = {"parts": [{"ref": "SW1", "partId": "btn-tact-6mm"}, {"ref": "SW2", "partId": "btn-tact-6mm"},
                        {"ref": "BZ1", "partId": "buzzer-active-5v"}, {"ref": "R1", "partId": "res-tht", "value": "220"},
                        {"ref": "R2", "partId": "res-tht", "value": "1k"}, {"ref": "D1", "partId": "led-5mm-red"}],
              "nets": [], "pin_modes": []}
    conn, problems = bench.place(design, board, bb, cat)
    assert not [p for p in problems if "is full" in p], problems
    holes = [h for p in conn["parts"] for hs in p["pins"].values() for h in hs]
    assert len(holes) == len(set(holes))                              # no two pins share a hole


def test_a_clean_rerun_is_the_next_version_of_the_same_idea(env):
    """A rerun designs the idea again from nothing, in the same folder, and lands as version 2: one idea, one card."""
    db = env
    first = session.start(db, PROMPT, "nikhil")
    run_to_electrical(db, first["jobId"])
    assert wire_then_code(db, first["jobId"], bench_submission())["state"] == "done"
    d = gitops.design_dir("nikhil", first["slug"])
    assert db.ideas.find_one({"slug": first["slug"]})["version"] == 1

    db.claude_sessions.insert_one({"_id": f"nikhil:{first['slug']}", "sessionId": "the-last-forge"})
    left = session.body_folder() / "base.stl"
    assert left.exists()                                                # the last version's model is still in the work folder
    again = session.start(db, PROMPT, "nikhil", slug=first["slug"], fresh=True)
    assert again["slug"] == first["slug"] and again["kind"] == "version"
    assert not db.claude_sessions.find_one({"_id": f"nikhil:{first['slug']}"}) and not left.exists()   # nothing to resume or reuse
    assert again["gates"][0] == "design_choices" and "merge_review" not in again["gates"]
    assert sorted(p.name for p in d.iterdir()) == ["idea.md", "phase-0"]   # only this version's picks: the last design is gone
    assert "Change request" not in (d / "idea.md").read_text()
    run_to_electrical(db, again["jobId"])
    r = wire_then_code(db, again["jobId"], bench_submission("330"))
    assert r["state"] == "done"
    idea = db.ideas.find_one({"slug": first["slug"]})
    assert idea["version"] == 2 and [v["n"] for v in idea["versions"]] == [1, 2] and idea["versions"][1]["kind"] == "version"
    assert db.ideas.count_documents({"userId": "nikhil"}) == 1
    home = views.overview(db, "nikhil")
    assert len(home) == 1 and home[0]["version"] == 2
    # the first version is still in the design's history on main
    log = gitops.git("log", "--format=%H", "main", "--", f"ideas/nikhil/{first['slug']}")
    assert idea["versions"][0]["sha"] in log.split()


def test_earlier_forges_of_a_project_fold_into_one_card(env, tmp_path, monkeypatch):
    from swarm import forge_run
    db = env
    user = "nikhil"                                            # the bench these tests set up
    monkeypatch.setattr(forge_run, "TEST_USER", user)
    runs = tmp_path / "runs"
    slugs = []
    for i in range(3):
        s = session.start(db, PROMPT, user)
        slugs.append(s["slug"])
        if i < 2:                                              # the third never landed
            run_to_electrical(db, s["jobId"])
            wire_then_code(db, s["jobId"], bench_submission())
        (runs / f"2026010{i}").mkdir(parents=True)
        (runs / f"2026010{i}" / "record.json").write_text(json.dumps(
            {"runId": f"2026010{i}", "project": {"id": "flashlight"}, "slug": s["slug"], "jobId": s["jobId"], "endedAt": f"2026-01-0{i+1}"}))
    monkeypatch.setattr(forge_run, "RUNS", runs)
    db.ideas.update_many({}, {"$unset": {"versions": 1, "version": 1}})   # as they were before versions existed
    keep = forge_run.project_slug(db, {"id": "flashlight"})
    assert keep == slugs[1]                                    # the newest that landed carries on
    home = views.overview(db, user)
    assert [e["slug"] for e in home] == [keep] and home[0]["version"] == 2 and set(home[0]["earlier"]) == {slugs[0], slugs[2]}
    assert forge_run.project_slug(db, {"id": "flashlight"}) == keep    # the same on every rerun
