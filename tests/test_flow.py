"""End-to-end dry run of the architecture with fake role agents, an in-memory Mongo and an
in-memory checkpointer: plan -> lease -> gates -> retry with learning -> crash/resume -> merge."""
import json
from pathlib import Path

import mongomock
import pytest
from langgraph.checkpoint.memory import MemorySaver

from forge import gitops, ledger, plan
from runner.graph import build_graph
from runner.main import step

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


def fake_physics(ctx):
    d = Path(ctx["design_dir"]) / "phase-3"
    d.mkdir(parents=True, exist_ok=True)
    (d / "calcs.py").write_text(CALCS)
    ctx["record"]("write", "phase-3/calcs.py")
    (d / "assumptions.md").write_text("LED current 1.4 A, runtime 2.0 h on one 18650.")
    ctx["record"]("write", "phase-3/assumptions.md")
    (d / "behaviour.json").write_text(json.dumps([{"name": "switch on", "switch": "on", "expect_led": "on"},
                                                  {"name": "switch off", "switch": "off", "expect_led": "off"}]))
    ctx["record"]("write", "phase-3/behaviour.json")


def fake_mechanical(ctx):
    from forge import mech
    d = Path(ctx["design_dir"]) / "phase-6"
    d.mkdir(parents=True, exist_ok=True)
    p = {"body_outer_d_mm": 24, "head_outer_d_mm": 28, "wall_mm": 2, "body_len_mm": 96, "head_len_mm": 14}
    (d / "enclosure.json").write_text(json.dumps(p))
    ctx["record"]("write", "phase-6/enclosure.json")
    mech.write_stl(p, d / "enclosure.stl")
    ctx["record"]("write", "phase-6/enclosure.stl")


def make_electrical(crash_on_attempt=None):
    def fake_electrical(ctx):
        if ctx["attempt"] == crash_on_attempt:
            ctx["record"]("tool_call", "create_schematic")        # work was sent, then the process died
            raise KeyboardInterrupt("simulated kill -9")
        d = Path(ctx["design_dir"]) / "phase-5"
        d.mkdir(parents=True, exist_ok=True)
        for f in ["flashlight.kicad_sch", "flashlight.kicad_pcb", "schematic.pdf", "F_Cu.gtl"]:
            (d / f).write_text(f"attempt {ctx['attempt']}")
        for label in ["create_schematic", "batch_add_and_connect", "run_erc (read-back)", "export_schematic_pdf"]:
            ctx["record"]("tool_call", label)
        (d / "bom.json").write_text(json.dumps([{"partId": p, "qty": 1} for p in
            ["led-xpl-hi", "drv-cc-1a5", "sw-latch-8mm", "bat-18650-holder", "fuse-poly-2a"]]))
        ctx["record"]("write", "phase-5/bom.json")
        (d / "netlist.txt").write_text(NETLIST)
        if ctx["attempt"] == 1:
            return {"errors": ["clearance LED pad / BAT+ 0.15 < 0.20 mm", "unconnected net SW1.2"]}
        return {"errors": []}
    return fake_electrical


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("IDEAS_REPO", str(tmp_path / "ideas-repo"))
    monkeypatch.delenv("KICAD_VERSION_CMD", raising=False)
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    return mongomock.MongoClient().forge, MemorySaver()


def test_plan_validator_enforces_v1_rule():
    ok, rejected = plan.validate_plan({"electrical_drc": [
        {"kind": "tool_call", "tool": "add_schematic_component", "partId": "sw-latch-8mm"},
        {"kind": "tool_call", "tool": "add_schematic_component", "partId": "mcu-attiny85"},
        {"kind": "tool_call", "tool": "delete_everything"}]})
    assert len(ok["electrical_drc"]) == 1
    assert [r["reason"] for r in rejected] == ["part mcu-attiny85 violates the V1 rule",
                                               "tool delete_everything not on the electrical_drc allowlist"]


def test_full_run_with_retry_and_merge(env):
    db, saver = env
    job_id = ledger.create_job(db, "flashlight-500", PROMPT, "nikhil")
    assert db.actions.count_documents({"jobId": job_id, "status": "pending"}) == 16   # plan exists first
    graph = build_graph(db, {"Physics": fake_physics, "Electrical": make_electrical(), "Mechanical": fake_mechanical}, saver)

    assert step(db, graph, "R1")
    job = db.jobs.find_one({"_id": job_id})
    assert job["kind"] == "new" and job["status"] == "done"                            # new idea: straight to main
    assert [g["gateId"] for g in job["gates"]] == ["physics_calcs", "electrical_drc", "mechanical_fit"]
    assert all(g["status"] == "verified" for g in job["gates"])
    gates = list(db.actions.find({"jobId": job_id, "gateId": "electrical_drc", "kind": "gate"}).sort("attempt", 1))
    assert [(g["attempt"], g["passed"]) for g in gates] == [(1, False), (2, True)]
    assert db.learnings.count_documents({"gate": "electrical_drc"}) == 1               # failure became a lesson
    main1 = gitops.git("rev-parse", "main")
    assert db.ideas.find_one({"slug": "flashlight-500"})["mainSha"] == main1
    assert not db.actions.count_documents({"jobId": job_id, "status": "pending"})

    # A change to the existing idea: runs on a branch and waits for a human merge review.
    job2 = ledger.create_job(db, "flashlight-500", "Make it 800 lumens", "nikhil")
    assert step(db, graph, "R1")
    j2 = db.jobs.find_one({"_id": job2})
    assert j2["kind"] == "evolve" and j2["status"] == "awaiting_merge"
    assert gitops.git("rev-parse", "main") == main1                                    # main untouched until merge
    assert "Change request: Make it 800 lumens" in gitops.git("show", f"{j2['branch']}:ideas/nikhil/flashlight-500/idea.md")
    db.jobs.update_one({"_id": job2}, {"$set": {"status": "merge_approved"}})          # UI merge button
    assert step(db, graph, "R1")
    assert db.jobs.find_one({"_id": job2})["status"] == "done"
    assert gitops.git("rev-parse", "main") != main1


def test_crash_mid_electrical_resumes_without_replaying_physics(env):
    db, saver = env
    job_id = ledger.create_job(db, "flashlight-500", PROMPT, "nikhil")
    calls = []
    physics = lambda ctx: (calls.append("physics"), fake_physics(ctx))
    crashing = build_graph(db, {"Physics": physics, "Electrical": make_electrical(crash_on_attempt=1), "Mechanical": fake_mechanical}, saver)
    with pytest.raises(KeyboardInterrupt):
        step(db, crashing, "R1")
    assert db.jobs.find_one({"_id": job_id})["status"] == "running"                    # dead runner, live lease

    db.jobs.update_one({"_id": job_id}, {"$set": {"leaseUntil": ledger.now().replace(year=2000)}})  # lease expires
    healthy = build_graph(db, {"Physics": physics, "Electrical": make_electrical(), "Mechanical": fake_mechanical}, saver)
    assert step(db, healthy, "R2")
    job = db.jobs.find_one({"_id": job_id})
    assert job["status"] == "done" and job["runnerId"] == "R2"
    assert calls == ["physics"]                                                        # Physics ran once only
    dead = list(db.actions.find({"jobId": job_id, "superseded": True}))
    assert dead and all(d["status"] == "sent" for d in dead)                          # sent, never verified
    assert sum(d["label"] == "create_schematic" for d in dead) == 2                   # the crash + failed try
    assert db.actions.count_documents({"jobId": job_id, "label": "create_schematic", "status": "verified"}) == 1


def test_reverify_reruns_only_gates_whose_system_changed(env, monkeypatch):
    db, saver = env
    job_id = ledger.create_job(db, "flashlight-500", PROMPT, "nikhil")
    calls = []
    roles = {"Physics": lambda c: (calls.append("P"), fake_physics(c)),
             "Electrical": lambda c: (calls.append("E"), make_electrical()(c))[1], "Mechanical": fake_mechanical}
    graph = build_graph(db, roles, saver)
    step(db, graph, "R1")
    calls.clear()
    monkeypatch.setenv("KICAD_VERSION_CMD", "echo design-rules-bumped")                # kicad system changes
    db.jobs.update_one({"_id": job_id}, {"$set": {"status": "queued"}, "$inc": {"run": 1}})
    step(db, graph, "R1")
    assert calls == ["E"]                                                              # Physics stayed verified
    assert db.jobs.find_one({"_id": job_id})["status"] == "done"


def test_cancel_halts_before_work(env):
    db, saver = env
    job_id = ledger.create_job(db, "flashlight-500", PROMPT, "nikhil")
    graph = build_graph(db, {"Physics": fake_physics, "Electrical": make_electrical(), "Mechanical": fake_mechanical}, saver)
    job = ledger.lease(db, "R1")
    db.jobs.update_one({"_id": job_id}, {"$set": {"status": "cancel"}})
    out = graph.invoke({"job_id": str(job_id)}, {"configurable": {"thread_id": "t", "runner_id": "R1"}})
    assert out["halt_reason"] == "cancelled"
    assert not db.actions.count_documents({"jobId": job_id, "status": "sent"})


def test_role_crash_fails_the_gate_but_not_the_runner(env):
    db, saver = env
    job_id = ledger.create_job(db, "flashlight-500", PROMPT, "nikhil")

    def broken(ctx):
        raise RuntimeError("KiCad MCP server not found")
    graph = build_graph(db, {"Physics": fake_physics, "Electrical": broken, "Mechanical": fake_mechanical}, saver)
    assert step(db, graph, "R1")                                                       # no exception escapes
    job = db.jobs.find_one({"_id": job_id})
    assert job["status"] == "failed" and job["gates"][0]["status"] == "verified"
    fails = list(db.actions.find({"jobId": job_id, "gateId": "electrical_drc", "kind": "gate"}))
    assert len(fails) == 4 and "KiCad MCP server not found" in fails[0]["output"]


def test_parse_erc():
    from runner.roles import parse_erc
    assert parse_erc("ERC result: 0 violation(s)") == []
    assert parse_erc("ERC result: 2 violation(s)\n  Errors: 0  Warnings: 2  Info: 0\n\n1. [warning] x") == []
    assert len(parse_erc("ERC result: 1 violation(s)\n  Errors: 1  Warnings: 0\n\n1. [error] Pin not connected @ (1, 2)")) == 1
    assert parse_erc("Failed to run ERC: kicad-cli not found")


def test_failed_gate_becomes_a_lesson_for_the_retry_and_for_later_jobs(env):
    db, saver = env
    seen = []
    def electrical(ctx):
        seen.append(list(ctx["recall"]))
        return make_electrical()(ctx)
    reflect = lambda gate, idea, failure, trace: f"lesson: keep 0.2 mm clearance ({len(trace)} steps seen)"
    graph = build_graph(db, {"Physics": fake_physics, "Electrical": electrical, "Mechanical": fake_mechanical},
                        saver, reflect=reflect)
    ledger.create_job(db, "flashlight-500", PROMPT, "nikhil")
    step(db, graph, "R1")
    assert seen[0] == [] and any("LESSON" in r for r in seen[1]) and any("FAILED the check" in r for r in seen[1])
    assert db.actions.count_documents({"label": "lesson learned"}) == 1
    ledger.create_job(db, "another-light", "A desk lamp", "nikhil")                    # a different idea, later
    step(db, graph, "R1")
    assert any("LESSON" in r for r in seen[2])                                         # starts with the lesson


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
