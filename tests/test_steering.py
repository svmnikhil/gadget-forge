"""Driving and steering a forge from the project screen's side pane: a message runs as the idea's owner, the
swarm's own messages stay with the swarm, and what a person types while the crew works reaches it at its next step."""
import time

import pytest

from forge import runner, session, thread
import test_flow
from test_flow import env  # noqa: F401
from test_viewer_conversation import fake_claude, FAKE  # noqa: F401


def started_runs(r, monkeypatch):
    seen = []
    monkeypatch.setattr(r, "run", lambda d, slug, msgs, user=None: seen.append((user, slug, [m["text"] for m in msgs])))
    return seen


def test_a_message_on_the_crews_project_runs_as_the_crew_not_as_the_viewer(env, monkeypatch):
    db = env
    r = runner.Runner(lambda: db, user="demo")
    seen = started_runs(r, monkeypatch)
    thread.queue(db, "test-user", "robot-plant-buddy", "make the face bigger")
    thread.queue(db, "demo", "robot-plant-buddy", "my own plant buddy: add a buzzer")    # same slug, another person's idea
    r.tick(db)
    time.sleep(0.2)
    assert sorted(seen) == [("demo", "robot-plant-buddy", ["my own plant buddy: add a buzzer"]),
                            ("test-user", "robot-plant-buddy", ["make the face bigger"])]


def test_the_viewer_runner_leaves_the_swarms_own_messages_alone(env, monkeypatch):
    db = env
    r = runner.Runner(lambda: db, user="demo")
    seen = started_runs(r, monkeypatch)
    thread.queue(db, "test-user", "pong", "The test user answers: a half-size breadboard.", by="swarm")
    r.tick(db)
    time.sleep(0.2)
    assert seen == [] and thread.queued(db, by="swarm")[0]["text"].startswith("The test user")
    from swarm import forge_run
    assert [m["text"] for m in forge_run._mine(db, "pong")] == ["The test user answers: a half-size breadboard."]
    thread.queue(db, "test-user", "pong", "a person typed this on the crew's project")
    assert len(forge_run._mine(db, "pong")) == 1                     # a person's message is not handed to a swarm turn


def test_a_turn_runs_and_reports_on_the_owners_thread(env, fake_claude):
    db = env
    r = runner.Runner(lambda: db, user="demo")
    thread.queue(db, "test-user", "pong", "is the buzzer loud enough?")
    r.run(db, "pong", thread.queued(db, by="person"), user="test-user")
    run = db.runs.find_one()
    assert run["userId"] == "test-user" and run["status"] == "done"
    assert db.claude_sessions.find_one({"_id": "test-user:pong"})
    said = thread.messages(db, "test-user", "pong")
    assert said[-1]["source"] == "headless" and thread.messages(db, "demo", "pong") == []
    assert not r.busy("test-user", "pong") and r.slugs("test-user") == []


def test_what_a_person_types_mid_run_reaches_the_crew_at_its_next_step(env, monkeypatch):
    db = env
    job = session.start(db, test_flow.PROMPT, "nikhil")
    from gadgetforge import mcp_server
    monkeypatch.setattr(mcp_server, "db", lambda: db)
    monkeypatch.setattr(mcp_server, "USER", "nikhil")
    monkeypatch.setattr(mcp_server, "RUN_ID", "run-42")
    assert "the_user_just_said" not in mcp_server.forge_brief(job["jobId"])
    thread.queue(db, "nikhil", job["slug"], "use a warmer white LED")
    thread.queue(db, "nikhil", job["slug"], "the swarm's own note", by="swarm")
    got = mcp_server.forge_brief(job["jobId"])["the_user_just_said"]
    assert got["messages"] == ["use a warmer white LED"] and "outranks your plan" in got["rule"]
    m = thread.messages(db, "nikhil", job["slug"])[0]
    assert m["status"] == "sent" and m["midRun"] and m["runId"] == "run-42"
    assert "the_user_just_said" not in mcp_server.forge_status(job["jobId"])       # handed over once
    assert [x["text"] for x in thread.queued(db)] == ["the swarm's own note"]
    monkeypatch.setattr(mcp_server, "RUN_ID", None)                                 # Claude in the desktop app: not handed over
    thread.queue(db, "nikhil", job["slug"], "another thought")
    assert "the_user_just_said" not in mcp_server.forge_brief(job["jobId"])


def test_the_crew_is_told_how_to_take_a_mid_run_message():
    assert "the_user_just_said" in runner.HEADLESS_RULES and "arrive in your next turn" not in runner.HEADLESS_RULES


def test_stopping_says_so_on_the_thread_and_the_page_offers_carry_on(env, monkeypatch):
    db = env
    from fastapi.testclient import TestClient
    from api import app as api_app
    monkeypatch.setattr(api_app, "db", lambda: db)
    r = runner.Runner(lambda: db, user="demo")
    monkeypatch.setattr(api_app, "RUNNER", r)

    stopped = []
    monkeypatch.setattr(runner, "stop_group", stopped.append)
    r.active[r.key("test-user", "pong")] = {"proc": "the session", "runId": "x"}
    c = TestClient(api_app.app)
    assert c.post("/runs/pong/stop?user=demo").json() == {"stopped": False}         # not this person's run
    assert c.post("/runs/pong/stop?user=test-user").json() == {"stopped": True} and stopped == ["the session"]
    assert "Carry on picks up from here" in thread.messages(db, "test-user", "pong")[-1]["text"]
    st = c.get("/runner?user=test-user").json()
    assert st["active"] == ["pong"] and "swarmBusy" in st
    from pathlib import Path
    page = (Path(api_app.__file__).parent / "static" / "index.html").read_text()
    for must in ("carryOn()", "Steer the crew", "Read by the crew while it worked", "Next in line"):
        assert must in page


def test_a_message_read_mid_run_while_its_turn_waited_is_not_run_twice(env, fake_claude):
    db = env
    r = runner.Runner(lambda: db, user="demo")
    thread.queue(db, "test-user", "pong", "louder buzzer")
    msgs = thread.queued(db, by="person")
    thread.take_for_run(db, "test-user", "pong", "the-swarms-run")       # the running session read it at its next step
    r.run(db, "pong", msgs, user="test-user")
    assert db.runs.count_documents({}) == 0 and not r.busy("test-user", "pong")


def test_gadget_forges_own_notes_go_to_whoever_drives_the_forge(env):
    db = env
    thread.queue(db, "test-user", "pong", "The test user answers: USB.", by="swarm")
    thread.wake(db, "test-user", "pong", "Every design gate has passed. Review the finished gadget")
    thread.queue(db, "nikhil", "lamp", "make it brighter")
    thread.wake(db, "nikhil", "lamp", "A part was found.")
    thread.wake(db, "nikhil", "fresh-idea", "You chose: USB.")
    by = {(m["userId"], m["text"][:12]): m["by"] for m in db.messages.find({"source": "system"})}
    assert by == {("test-user", "Every design"): "swarm", ("nikhil", "A part was f"): "person", ("nikhil", "You chose: U"): "person"}
