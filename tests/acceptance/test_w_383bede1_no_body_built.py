"""W-383bede1, roadmap step 20 (the director chose: build no body): a forge job builds nothing for the body.

What this fixes:

  method/gates.yaml no longer plans mechanical_bench. Its definition is parked, unchanged, under `dormant`
  with a comment saying it waits for real shells, so the shell element's gate can still be called directly.

  A new job's gates are goal_spec, physics_calcs, electrical_bench. It lands on main when the electrical
  stage passes. A change to an existing idea goes to its merge review straight after the electrical stage.
  Neither writes a phase-6 directory.

  The change summary does not list the cover as not proven and names no Mechanical gate. The brief of every
  gate (task, submit schema, rules), the shadow-review prompt, the finding schema and the plugin's text say
  nothing of a cover, a tray or a hinge. (roles/Steve.md belongs to another element and is not read here.)

No network: an in-memory database and a temporary ideas repository; scripted designs stand in for Claude.
"""
import json
import re
from pathlib import Path

import mongomock
import pytest
import yaml
from bson import ObjectId

ROOT = Path(__file__).resolve().parents[2]
PROMPT = "A desk light with a push button that toggles an LED"
BODY_WORDS = re.compile(r"\b(?:covers?|trays?|hinged?|hinges)\b", re.I)
BENCH_LINE = "the real circuit on your bench (Bring-up measurements)"

SPEC = {"intent": "A desk indicator light toggled by its push button",
        "use_context": "sits on a desk; one person presses the button",
        "functional": [{"id": "F1", "text": "pressing the button toggles the LED"}],
        "constraints": [{"id": "C1", "text": "parts cost under 25 dollars"}],
        "interfaces": [{"id": "I1", "kind": "press", "need": "press the button"},
                       {"id": "I2", "kind": "light", "need": "see the LED"}],
        "acceptance": [{"name": "pressed", "switch": "on", "expect_led": "on"},
                       {"name": "released", "switch": "off", "expect_led": "off"}]}

PHYSICS = {"calcs_py": 'import json\nprint(json.dumps({"led_current_a": 0.008, "power_w": 0.04, "runtime_h": None, "junction_temp_c": 30}))\n',
           "assumptions_md": "USB powered desk light.\nResults: led_current_a = 0.008 A\n"}

FIRMWARE = ("const uint8_t LED = 9; const uint8_t BTN = 2; const unsigned long DB = 30;\n"
            "bool on_ = false; int lastR = HIGH; int stable = HIGH; unsigned long tEdge = 0;\n"
            "void setup(){ pinMode(LED, OUTPUT); pinMode(BTN, INPUT_PULLUP); digitalWrite(LED, LOW); }\n"
            "void loop(){ int r = digitalRead(BTN);\n"
            "  if (r != lastR) { tEdge = millis(); lastR = r; }\n"
            "  if (millis() - tEdge >= DB && r != stable) { stable = r;\n"
            "    if (stable == LOW) { on_ = !on_; digitalWrite(LED, on_ ? HIGH : LOW); } } }\n")


def bench(resistor="220"):
    return {"parts": [{"ref": "R1", "partId": "res-tht", "value": resistor}, {"ref": "D1", "partId": "led-5mm-white"},
                      {"ref": "SW1", "partId": "btn-tact-6mm"}],
            "nets": [{"name": "LED_DRV", "pins": ["U1.D9", "R1.1"], "purpose": "drive"},
                     {"name": "LED_A", "pins": ["R1.2", "D1.A"], "purpose": "limited current"},
                     {"name": "GND", "pins": ["U1.GND", "D1.K", "SW1.2"], "purpose": "return"},
                     {"name": "BTN", "pins": ["U1.D2", "SW1.1"], "purpose": "button"}],
            "pin_modes": [{"pin": "D9", "mode": "dout", "purpose": "LED"},
                          {"pin": "D2", "mode": "din_pullup", "purpose": "button"}],
            "bringup": [{"step": "power up", "measure": "5V to GND", "expect": "about 5 V"},
                        {"step": "press once", "measure": "voltage at D9", "expect": "near 5 V, LED lit"},
                        {"step": "press again", "measure": "voltage at D9", "expect": "near 0 V, LED off"}],
            "firmware": FIRMWARE,
            "rationale": "a button on a pull-up input toggles an LED through a series resistor"}


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("IDEAS_REPO", str(tmp_path / "ideas-repo"))
    monkeypatch.setenv("GF_FW_OFF", "1")
    monkeypatch.delenv("KICAD_VERSION_CMD", raising=False)
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    d = mongomock.MongoClient().forge
    d.settings.insert_one({"_id": "nikhil", "boardId": "board-nano", "breadboardId": "bb-400"})
    return d


def said(obj):
    """Every word about a printed body in what a user or an agent is shown."""
    text = obj if isinstance(obj, str) else json.dumps(obj, default=str)
    return sorted({w.lower() for w in BODY_WORDS.findall(text)})


def shown(brief):
    """The parts of a brief that code writes: not the role file, not catalogue data."""
    return {k: brief.get(k) for k in ("task", "submit_schema", "rules_the_code_checks", "next")}


def through_electrical(session, db, jid, resistor="220"):
    """Run a job through its four stages; -> (briefs, submit results), the last result being the firmware one."""
    briefs, results = [], []
    for gate, design in (("goal_spec", SPEC), ("physics_calcs", PHYSICS), ("electrical_bench", bench(resistor)),
                         ("firmware_bench", {"firmware": bench(resistor)["firmware"], "rationale": "test"})):
        b = session.brief(db, jid)
        assert b["state"] == "design" and b["gate"] == gate, f"expected to be briefed for {gate}, got {b.get('state')} {b.get('gate')}"
        briefs.append(b)
        r = session.submit(db, jid, gate, design)
        assert r["accepted"] and r["passed"], f"{gate} did not pass: {r.get('output') or r.get('reason')}"
        results.append(r)
    return briefs, results


def tree(branch="main"):
    from forge import gitops
    return gitops.git("ls-tree", "-r", "--name-only", branch).splitlines()


def test_the_method_plans_no_mechanical_stage_and_parks_it_under_dormant():
    text = (ROOT / "method" / "gates.yaml").read_text()
    method = yaml.safe_load(text)
    assert [g["gateId"] for g in method["gates"]] == ["goal_spec", "physics_calcs", "electrical_bench", "firmware_bench", "merge_review"]
    labels = [s["label"] for g in method["gates"] for s in g.get("steps", [])]
    assert not [x for x in labels if x.startswith("phase-6")], f"a planned gate still writes body files: {labels}"
    parked = {g["gateId"]: g for g in method.get("dormant", [])}
    assert {"electrical_drc", "mechanical_fit", "mechanical_bench"} <= set(parked), f"dormant holds {sorted(parked)}"
    g = parked["mechanical_bench"]
    assert g["role"] == "Archie" and g["check"] == "gate_mechanical_bench"
    assert g["dependsOn"] == ["method", "catalogue"] and g["thresholds"] == {"min_clearance_mm": 3.0}
    assert [s["label"] for s in g["steps"]] == ["phase-6/cover.json", "phase-6/cover.stl", "phase-6/print.md"]
    m = re.search(r"^dormant:", text, re.M)
    assert m, "method/gates.yaml has lost its dormant section"
    before, after = text[:m.start()], text[m.start():]
    assert "mechanical_bench" not in before.split("\ngates:", 1)[1], "mechanical_bench is still among the planned gates"
    comments = " ".join(line.split("#", 1)[1] for line in (before.splitlines()[-4:] + after.splitlines()) if "#" in line)
    assert re.search(r"\bshells?\b", comments, re.I), "no comment under dormant says the mechanical stage waits for real shells"


def test_the_shell_gate_itself_is_kept_and_can_still_be_called():
    from forge import gates, plan
    assert callable(gates.gate_mechanical_bench) and callable(gates.gate_mechanical)
    assert plan.gate_defs()["mechanical_bench"]["thresholds"]["min_clearance_mm"] == 3.0
    for kept in ("forge/cover.py", "forge/tray.py", "forge/gates_mechanical.py"):
        assert (ROOT / kept).is_file(), f"{kept} was removed; it belongs to the shell element"


def test_a_new_job_lands_after_the_electrical_stage_and_builds_no_body(db):
    from forge import gitops, session
    job = session.start(db, PROMPT, "nikhil")
    assert job["kind"] == "new" and job["gates"] == ["goal_spec", "physics_calcs", "electrical_bench", "firmware_bench"]
    jid = job["jobId"]
    rows = list(db.actions.find({"jobId": ObjectId(jid)}))
    body = [r["label"] for r in rows if r.get("gateId") == "mechanical_bench" or str(r.get("label", "")).startswith("phase-6")]
    assert not body, f"the job still plans body work up front: {body}"

    _, results = through_electrical(session, db, jid)
    last = results[-1]
    assert last["state"] == "done" and last.get("commit"), f"after the electrical stage the job is {last.get('state')}, next {last.get('next_gate')}"
    st = session.status(db, jid)
    assert st["status"] == "done" and [g["gate"] for g in st["gates"]] == ["goal_spec", "physics_calcs", "electrical_bench", "firmware_bench"]
    assert all(g["status"] == "verified" for g in st["gates"])
    assert db.ideas.find_one({"slug": job["slug"]})["mainSha"] == last["commit"]

    ddir = gitops.design_dir("nikhil", job["slug"])
    assert (ddir / "phase-5" / "connections.json").exists()
    assert not (ddir / "phase-6").exists(), "a phase-6 directory was written"
    assert not [p for p in tree() if "phase-6" in p], "phase-6 files landed on main"
    assert not session.submit(db, jid, "mechanical_bench", {"clearance_mm": 3.0, "apertures": [], "rationale": "x"})["accepted"]
    assert not (ddir / "phase-6").exists()


def test_a_change_is_ready_to_merge_after_the_electrical_stage_and_its_summary_names_no_cover(db):
    from forge import gitops, session, views
    first = session.start(db, PROMPT, "nikhil")
    through_electrical(session, db, first["jobId"])
    change = session.start(db, "Use a 330 ohm resistor", "nikhil", slug=first["slug"])
    assert change["kind"] == "evolve"
    assert change["gates"] == ["goal_spec", "physics_calcs", "electrical_bench", "firmware_bench", "merge_review"]
    jid = change["jobId"]
    _, results = through_electrical(session, db, jid, "330")
    assert results[-1]["state"] == "awaiting_merge", f"after the electrical stage the change is {results[-1].get('state')}"
    assert session.status(db, jid)["status"] == "awaiting_merge"

    s = views.summary(db, session._job(db, jid))
    assert s["canMerge"] and s["state"] == "waiting for your merge review"
    assert [g["name"] for g in s["gates"]] == ["Goal spec", "Physics", "Electrical", "Firmware", "Merge review"]
    assert s["proven"], "the summary lost what the electrical checks proved"
    assert BENCH_LINE in s["notProven"], "the summary no longer says the real circuit is unproven"
    assert said(s["notProven"]) == [], f"the summary still lists a body as not proven: {s['notProven']}"
    assert said({k: v for k, v in s.items() if k not in ("change", "intent", "proven")}) == [], \
        f"the change summary still mentions: {said(s)}"

    m = session.merge(db, jid)
    assert m["merged"], m.get("reason")
    assert said(m["summary"]["notProven"]) == []
    assert not (gitops.design_dir("nikhil", first["slug"]) / "phase-6").exists()
    assert not [p for p in tree() if "phase-6" in p], "phase-6 files landed on main with the change"
    design = json.loads((gitops.design_dir("nikhil", first["slug"]) / "phase-5" / "design.json").read_text())
    assert design["parts"][0]["value"] == "330"


def test_no_brief_review_prompt_or_evidence_pack_speaks_of_a_cover(db):
    from forge import session
    jid = session.start(db, PROMPT, "nikhil")["jobId"]
    briefs, results = through_electrical(session, db, jid)
    for b in briefs:
        assert b["task"] and b["submit_schema"]["properties"], f"the {b['gate']} brief lost its task or schema"
        assert said(shown(b)) == [], f"the {b['gate']} brief still mentions: {said(shown(b))}"
    for r in results:
        review = r["shadow_review"]
        assert review["rubric"] and review["instructions"]
        assert said(review) == [], f"the {r['gate']} review prompt still mentions: {said(review)}"
    assert said(session.Finding.model_json_schema()) == [], "the finding schema still points a reviewer at a cover"
    assert said(session.brief(db, jid)) == [], "the finished job's brief still mentions a cover"
    for gate in ("goal_spec", "physics_calcs", "electrical_bench", "firmware_bench"):
        ev = session.evidence(db, jid, gate)
        assert ev["gate_output"], f"no evidence for {gate}"
        assert not {"cover", "print_md"} & set(ev), f"the {gate} evidence pack offers cover files"
        assert "phase-6" not in json.dumps(ev["renders"]), f"the {gate} evidence pack points into phase-6"


def test_the_plugin_promises_no_cover():
    files = sorted((ROOT / "plugin").rglob("*.md"))
    assert any(f.name == "SKILL.md" and f.parent.name == "forge-gadget" for f in files), "the forge-gadget skill is missing"
    for f in files:
        assert said(f.read_text()) == [], f"{f.relative_to(ROOT)} still mentions: {said(f.read_text())}"
    skill = (ROOT / "plugin" / "gadgetforge" / "skills" / "forge-gadget" / "SKILL.md").read_text()
    assert "goal spec" in skill and "forge_submit" in skill and "awaiting_merge" in skill, "the skill lost its workflow"
