"""An unattended forge: a title and a description in, a saved result out, and nobody asked along the way."""
import json

import pytest

from forge import parts, runner, session, thread, tray
from swarm import forge_run
from swarm.gate import GATE
from test_flow import BENCH_FW, PHYSICS, SPEC, bench_submission, env  # noqa: F401
from test_parts import OLED

PROJECT = {"id": "ible-plant-buddy", "title": "Desk indicator", "description": "A light I can switch with a button.",
           "source": "https://example.org/project"}
U = forge_run.TEST_USER


@pytest.fixture()
def db(env, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(forge_run, "RUNS", tmp_path / "swarm-runs")
    monkeypatch.setattr(parts, "FETCHED", tmp_path / "fetched.json")
    monkeypatch.setattr(runner, "RUNS", tmp_path / "runs")
    for c in ("part_requests", "messages", "runs", "settings"):
        env[c].delete_many({})
    return env


def crew(db, script):
    """Stands in for the crew's session: each turn does the next thing in `script`."""
    state = {"n": 0, "seen": []}

    def turn(d, slug, msgs):
        state["seen"].append((slug, [m["text"] for m in msgs]))
        thread.mark(d, [m["_id"] for m in msgs], "sent")
        step = script[min(state["n"], len(script) - 1)]
        state["n"] += 1
        step(d, state, slug, msgs)
    return turn, state


def start_and_ask(d, state, slug, msgs):
    """The forge has already started the project's design: the crew picks it up and asks a question."""
    job = d.jobs.find_one({"createdBy": U, "ideaSlug": slug}, sort=[("createdAt", -1)])
    assert f'forge_brief("{job["_id"]}")' in msgs[0]["text"] and "Do not call forge_start" in msgs[0]["text"]
    state["jid"], state["slug"] = str(job["_id"]), slug
    thread.say(d, U, slug, "Should it stay on after one press, or only while you hold the button?", "headless")


def spec_then_need_a_part(d, state, slug, msgs):
    assert session.submit(d, state["jid"], "goal_spec", SPEC)["passed"]
    assert session.submit(d, state["jid"], "physics_calcs", PHYSICS)["passed"]
    rid = parts.need(d, U, state["slug"], state["jid"], "a small screen", ["runs on 5 V"])["requestId"]
    # the real runner looks for the part after the turn and wakes the forge
    runner.Runner(lambda: d, user=U).fetch_parts(d, state["slug"], by="swarm",   # as the runner does after an unattended turn
                                                 launch=lambda cmd, run_id: parts.add(d, rid, OLED, tray.bench_parts()))


def wire_and_code(d, state, slug, msgs):
    assert session.submit(d, state["jid"], "electrical_bench", bench_submission())["passed"]
    assert session.submit(d, state["jid"], "firmware_bench", {"firmware": BENCH_FW, "rationale": "toggles on a press"})["passed"]
    from bodyhelp import body_submission
    r = session.submit(d, state["jid"], "body_bench", body_submission(board_len=165.1))
    assert r["state"] == "review_pending", r["output"]


def review(d, state, slug, msgs):
    """The fresh session the runner starts for the acceptance review."""
    from bodyhelp import acceptance
    assert "Review the finished gadget" in msgs[0]["text"]
    r = session.submit(d, state["jid"], "acceptance", acceptance(d, state["jid"]))
    assert r["state"] == "done", r["output"]


def test_a_project_is_forged_end_to_end_with_nobody_present(db):
    db.settings.insert_one({"_id": "demo", "boardId": "someone-elses-board"})
    turn, state = crew(db, [start_and_ask, spec_then_need_a_part, wire_and_code, review])
    asked = []
    rec = forge_run.run(db, PROJECT, turn=turn, ask_user=lambda p: asked.append(p) or "It should stay on after one press.")

    assert rec["status"] == "done" and rec["turns"] == 4 and rec["slug"] == state["slug"] == PROJECT["id"]
    assert rec["idea"] == "Desk indicator. A light I can switch with a button."            # title and description, nothing else
    assert "example.org" not in state["seen"][0][1][0]
    assert [g["status"] for g in rec["gates"]] == ["verified"] * 7 and rec["gates"][6]["role"] == "Steve" and rec["gates"][4]["role"] == "Linus" and rec["gates"][5]["role"] == "Archie"
    # the test user was asked once, with the conversation, and its answer reached the crew
    assert len(asked) == 1 and "only while you hold the button" in asked[0] and "no electronics background" in asked[0]
    assert rec["questions"] == [{"asked": "Should it stay on after one press, or only while you hold the button?",
                                 "answered": "It should stay on after one press."}]
    assert state["seen"][1] == (state["slug"], ["It should stay on after one press."])
    # the found part woke the crew without the test user being asked again
    assert "now in the catalogue" in state["seen"][2][1][0]
    assert rec["parts"][0]["status"] == "filled"
    # saved whole, with a hash per file
    out = forge_run.RUNS / rec["runId"]
    assert json.loads((out / "record.json").read_text())["status"] == "done"
    assert (out / "design" / "phase-5" / "firmware" / "firmware.ino").read_text() == BENCH_FW
    assert "design/phase-5/connections.json" in rec["files"] and all(len(h) == 64 for h in rec["files"].values())
    said = json.loads((out / "conversation.json").read_text())
    assert [m["role"] for m in said][:3] == ["user", "assistant", "user"]
    # a real user's bench and ideas were not touched; the test user got a bench of its own
    assert db.settings.find_one({"_id": "demo"})["boardId"] == "someone-elses-board"
    assert db.settings.find_one({"_id": U})["boardId"] == "board-nano"
    assert not db.jobs.find_one({"createdBy": "demo"})
    assert GATE.state()["running"] is None


def test_a_forge_that_stops_moving_ends_as_blocked_and_is_still_saved(db):
    def start_only(d, state, slug, msgs):
        if "jid" not in state:
            start_and_ask(d, state, slug, msgs)
    turn, state = crew(db, [start_only])
    rec = forge_run.run(db, PROJECT, turn=turn, ask_user=lambda p: None, max_turns=9)
    assert rec["status"] == "blocked" and rec["turns"] == 4                               # three turns that changed nothing end it
    assert rec["questions"][0]["answered"] == "Carry on."                                 # no answer came: it does not wait
    assert rec["lastWord"].startswith("Should it stay on")
    assert db.jobs.find_one({"createdBy": U})["status"] == "cancelled"                    # the unfinished job is closed
    assert rec["gates"][1]["status"] != "verified" and (forge_run.RUNS / rec["runId"] / "record.json").exists()
    assert GATE.state()["running"] is None


def test_a_crew_that_never_starts_a_design_is_recorded_as_such(db):
    """Only a project with no id leaves the start to the crew."""
    turn, _ = crew(db, [lambda d, state, slug, msgs: None])
    rec = forge_run.run(db, {k: v for k, v in PROJECT.items() if k != "id"}, turn=turn, ask_user=lambda p: None)
    assert rec["status"] == "no_job" and rec["turns"] == 1 and rec["files"] == {}


def test_it_does_not_start_while_another_session_runs(db):
    assert GATE.try_swarm("something else")
    try:
        assert forge_run.run(db, PROJECT, turn=lambda *a: None)["status"] == "busy"
    finally:
        GATE.release()


def test_the_unattended_crew_is_told_nobody_is_there_and_the_test_user_has_no_tools():
    cmd = runner.command("x", "cfg.json", claude="claude", unattended=True)
    assert "No person is present" in cmd[cmd.index("--append-system-prompt") + 1]
    assert "No person is present" not in runner.command("x", "cfg.json", claude="claude")[-1]
    tu = runner.test_user_command("x", "cfg.json", claude="claude")
    assert "--allowedTools" not in tu and {"Bash", "WebFetch", "Read", "Edit"} <= set(tu[tu.index("--disallowedTools") + 1].split(","))


def test_the_projects_file_gives_the_crew_a_title_and_description_only():
    p = forge_run.projects()["plant-buddy"]
    idea = forge_run.idea_text(p)
    assert idea.startswith("Robot Plant Buddy. ") and "moist" in idea
    assert "http" not in idea and "Instructables" not in idea and "Blueprint" not in idea
    assert p["reference"]["url"].startswith("https://www.instructables.com/") and p["rival"]["url"].startswith("https://www.blueprint.io/")


def test_the_viewer_starts_a_forge_lists_runs_and_refuses_while_busy(db, monkeypatch):
    from fastapi.testclient import TestClient
    from api import app as api_app
    monkeypatch.setattr(api_app, "db", lambda: db)
    started = []
    monkeypatch.setattr(forge_run, "run", lambda d, project: started.append(project["id"]))
    c = TestClient(api_app.app)
    assert [p["id"] for p in c.get("/swarm/projects").json()] == ["plant-buddy", "pong-handheld", "tamagotchi", "focus-timer", "night-light"]
    assert c.post("/swarm/forge/nope").status_code == 404
    assert c.post("/swarm/forge/plant-buddy").json() == {"started": True, "project": "plant-buddy"}
    for _ in range(200):
        if started:
            break
        __import__("time").sleep(0.01)
    assert started == ["plant-buddy"]
    assert GATE.try_swarm("busy")
    try:
        assert c.post("/swarm/forge/plant-buddy").status_code == 409
        assert c.get("/swarm/runs").json()["running"] == ["swarm", "busy"]
    finally:
        GATE.release()
    (forge_run.RUNS / "20261128-000000-abc123").mkdir(parents=True)
    (forge_run.RUNS / "20261128-000000-abc123" / "record.json").write_text(json.dumps({"runId": "r1", "status": "done", "files": {"a": "b"}}))
    assert c.get("/swarm/runs").json()["runs"] == [{"runId": "r1", "status": "done", "fileCount": 1}]


def test_a_forge_that_keeps_moving_but_never_finishes_ends_at_the_turn_cap(db):
    def start(d, state, slug, msgs):
        start_and_ask(d, state, slug, msgs)

    def ask_for_another_part(d, state, slug, msgs):
        parts.need(d, U, state["slug"], state["jid"], "yet another part", ["runs on 5 V"])
    turn, _ = crew(db, [start, ask_for_another_part])
    rec = forge_run.run(db, PROJECT, turn=turn, ask_user=lambda p: "ok", max_turns=5)
    assert rec["status"] == "stalled" and rec["turns"] == 5
    assert all(p["status"] == "not_found" for p in rec["parts"])                         # nothing is left waiting


def test_the_crews_own_forges_sit_in_the_one_project_list_with_no_section_of_their_own():
    from pathlib import Path
    page = (Path(forge_run.ROOT) / "api" / "static" / "index.html").read_text()
    from forge import cards
    assert cards.CREW_USER == "test-user" and "SWARM_USER='test-user'" in page       # /cards puts the crew's forges in the same list
    assert page.count('id="lib"') == 1 and "swarmlib" not in page and "Forged by the swarm" not in page
    assert "$('composer').hidden=true" in page                              # a crew forge cannot be steered from the page
    assert forge_run.TEST_USER == "test-user"
    steve = (Path(forge_run.ROOT) / "roles" / "skills" / "steve" / "screens.md").read_text()
    assert "does not get a new section" in steve


def test_a_rerun_of_a_project_is_its_next_version_on_the_same_card(db):
    from forge import views
    for _ in range(2):
        turn, state = crew(db, [start_and_ask, spec_then_need_a_part, wire_and_code, review])
        rec = forge_run.run(db, PROJECT, turn=turn, ask_user=lambda p: "It should stay on after one press.")
        assert rec["status"] == "done" and rec["slug"] == PROJECT["id"]
    idea = db.ideas.find_one({"userId": U, "slug": PROJECT["id"]})
    assert idea["version"] == 2 and [v["kind"] for v in idea["versions"]] == ["new", "version"]
    assert [e["slug"] for e in views.overview(db, U)] == [PROJECT["id"]]


def test_a_crew_that_starts_a_change_on_the_forges_own_idea_has_it_closed(db):
    """Told the idea but not the job, the crew once started a change on it and the forge followed that instead."""
    def start_a_change(d, state, slug, msgs):
        if "extra" not in state:
            state["extra"] = session.start(d, "the same again", U, slug=slug)["jobId"]
    turn, state = crew(db, [start_a_change])
    rec = forge_run.run(db, PROJECT, turn=turn, ask_user=lambda p: None, max_turns=3)
    from bson import ObjectId
    extra = db.jobs.find_one({"_id": ObjectId(state["extra"])})
    assert extra["status"] == "cancelled" and rec["jobId"] != state["extra"]
    assert [g["gate"] for g in rec["gates"]][0] == "design_choices" and "merge_review" not in [g["gate"] for g in rec["gates"]]
    assert any(q["asked"] == "the crew started another design" for q in rec["questions"])
