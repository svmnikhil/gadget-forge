"""The sprint "the viewer owns the conversation": truthful states (stale, stalled, pending), the shared thread,
the change summary, and the Claude Code runner's guard rails. A fake `claude` stands in for Claude Code."""
import json
import os
import stat
from datetime import timedelta

import pytest

from forge import ledger, runner, session, thread, toolchain, views
import test_flow
from test_flow import PROMPT, bench_submission, env, run_to_electrical  # noqa: F401


def has_mechanical(db, jid):
    return any(g["gateId"] == "mechanical_bench" for g in session._job(db, jid)["gates"])


def finish(db, jid):
    """Submit the mechanical stage only when the job's method still has one."""
    if has_mechanical(db, jid):
        session.submit(db, jid, "mechanical_bench", test_flow.COVER)


def landed(db):
    first = session.start(db, PROMPT, "nikhil")
    run_to_electrical(db, first["jobId"])
    test_flow.wire_then_code(db, first["jobId"], bench_submission())
    finish(db, first["jobId"])
    return first


def change_waiting(db, first):
    jid = session.start(db, "Use a 330 ohm resistor", "nikhil", slug=first["slug"])["jobId"]
    run_to_electrical(db, jid)
    test_flow.wire_then_code(db, jid, bench_submission("330"))
    finish(db, jid)
    return jid


def test_a_catalogue_change_marks_verified_work_stale_and_blocks_its_merge(env, monkeypatch):
    db = env
    first = landed(db)
    jid = change_waiting(db, first)
    job = session._job(db, jid)
    assert views.job_state(db, job)["canMerge"] and not views.job_state(db, job)["stale"]
    from forge import hashes
    monkeypatch.setattr(hashes, "catalogue_hash", lambda: "the-3w-module-was-corrected")
    st = views.job_state(db, job)
    want = {"electrical_bench", "firmware_bench", "body_bench"} | ({"mechanical_bench"} if has_mechanical(db, jid) else set())
    assert {s["gate"] for s in st["stale"]} == want                                       # goal spec and physics do not depend on it
    assert not st["canMerge"] and st["label"].startswith("stale")
    r = session.merge(db, jid)
    assert r["merged"] is False and r["reason"].startswith("stale") and r["summary"]["stale"]
    ov = views.overview(db, "nikhil")[0]
    assert ov["main"]["stale"] and ov["pending"]["stale"]
    assert session.status(db, jid)["stale"]


def test_an_abandoned_job_shows_as_stalled_not_running(env, monkeypatch):
    db = env
    jid = session.start(db, PROMPT, "nikhil")["jobId"]
    job = session._job(db, jid)
    assert views.job_state(db, job)["label"] == "working"
    monkeypatch.setenv("GF_STALL_HOURS", "0")
    st = views.job_state(db, job)
    assert st["stalled"] and st["label"].startswith("stalled") and not st["open"]
    assert not views.job_state(db, job, active_run=True)["stalled"]                       # a live Claude Code run is progress
    assert views.overview(db, "nikhil")[0]["stalled"] == 1


def test_home_overview_shows_main_and_the_pending_change(env):
    db = env
    first = landed(db)
    jid = change_waiting(db, first)
    e = views.overview(db, "nikhil")[0]
    assert e["onMain"] and e["main"]["label"] == "landed on main"
    assert e["pending"]["jobId"] == jid and e["pending"]["label"] == "waiting for your merge review"


def test_change_summary_lists_proven_unproven_and_blocking_findings(env):
    db = env
    first = landed(db)
    jid = change_waiting(db, first)
    session.review(db, jid, "electrical_bench", "concerns",
                   [{"severity": "blocking", "category": "function", "claim": "LED is under 10 lm", "evidence": "checks.json"}])
    s = views.summary(db, session._job(db, jid))
    assert s["canMerge"] and s["change"].startswith("Use a 330") and s["intent"]
    assert any("current-limited" in p or "LED" in p for p in s["proven"])
    assert "the real circuit on your bench (Bring-up measurements)" in s["notProven"]
    assert s["blockingFindings"][0]["claim"] == "LED is under 10 lm"
    assert [g["name"] for g in s["gates"]][-1] == "Merge review"


def test_the_thread_queues_viewer_messages_and_adopts_a_new_idea(env):
    db = env
    thread.queue(db, "nikhil", None, "a night light that turns on in the dark")
    q = thread.queued(db)
    assert len(q) == 1 and q[0]["slug"] == thread.NEW_IDEA and q[0]["source"] == "viewer"
    thread.mark(db, [q[0]["_id"]], "sent", "run1")
    thread.say(db, "nikhil", None, "Starting it now.", "headless", run_id="run1")
    thread.adopt(db, "nikhil", "run1", "a-night-light")
    texts = [m["text"] for m in thread.messages(db, "nikhil", "a-night-light")]
    assert texts == ["a night light that turns on in the dark", "Starting it now."]
    assert thread.say(db, "nikhil", "x", "y", "made-up-source") and db.messages.find_one({"slug": "x"})["source"] == "system"


def test_the_headless_command_can_never_merge_edit_or_use_a_shell(tmp_path):
    cmd = runner.command("hello", tmp_path / "mcp.json", session_id="abc", claude="claude")
    allowed = cmd[cmd.index("--allowedTools") + 1].split(",")
    denied = cmd[cmd.index("--disallowedTools") + 1].split(",")
    assert "mcp__gadgetforge__forge_merge" not in allowed and "mcp__gadgetforge__forge_merge" in denied
    assert all(a.startswith(("mcp__gadgetforge__forge_", "mcp__solidcraft__")) for a in allowed)
    assert {"Bash", "Edit", "Write"} <= set(denied)
    assert cmd[cmd.index("--resume") + 1] == "abc" and "--strict-mcp-config" in cmd
    assert "forge_say" in cmd[cmd.index("--append-system-prompt") + 1]


def test_the_runner_never_passes_an_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-be-used")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "also-not")
    env_ = runner.clean_env()
    assert "ANTHROPIC_API_KEY" not in env_ and "ANTHROPIC_AUTH_TOKEN" not in env_


FAKE = """#!/bin/sh
# stands in for Claude Code: prints a stream-json turn
case "$*" in *SIGNED_OUT*) echo '{"type":"result","is_error":true,"result":"Invalid API key. Please run /login"}'; exit 1;; esac
echo '{"type":"system","subtype":"init","session_id":"sess-123"}'
echo '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"mcp__gadgetforge__forge_brief","input":{"job_id":"x"}}]}}'
echo '{"type":"result","is_error":false,"result":"I read the thread; nothing to change.","num_turns":2,"total_cost_usd":0.01}'
"""


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    b = tmp_path / "bin"
    b.mkdir()
    f = b / "claude"
    f.write_text(FAKE)
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{b}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(runner, "RUNS", tmp_path / "runs")
    return f


def test_a_viewer_message_runs_claude_code_and_resumes_its_session(env, fake_claude):
    db = env
    r = runner.Runner(lambda: db, user="nikhil")
    thread.queue(db, "nikhil", "desk-light", "is it bright enough?")
    msgs = thread.queued(db)
    r.run(db, "desk-light", msgs)
    run = db.runs.find_one()
    assert run["status"] == "done" and run["sessionId"] == "sess-123" and run["turns"] == 2
    assert db.claude_sessions.find_one({"_id": "nikhil:desk-light"})["sessionId"] == "sess-123"
    out = thread.messages(db, "nikhil", "desk-light")
    assert out[0]["status"] == "sent" and out[-1]["source"] == "headless" and "nothing to change" in out[-1]["text"]
    thread.queue(db, "nikhil", "desk-light", "make it 300 lm")
    seen = {}
    real = runner.command
    runner.command = lambda *a, **k: seen.setdefault("cmd", real(*a, **k))
    try:
        r.run(db, "desk-light", thread.queued(db))
    finally:
        runner.command = real
    assert seen["cmd"][seen["cmd"].index("--resume") + 1] == "sess-123"


def test_a_signed_out_claude_code_is_reported_plainly(env, fake_claude):
    db = env
    r = runner.Runner(lambda: db, user="nikhil")
    thread.queue(db, "nikhil", "desk-light", "SIGNED_OUT please")
    r.run(db, "desk-light", thread.queued(db))
    st = r.status(db)
    assert st["signedOut"] and "run `claude` once" in st["lastError"]
    assert thread.messages(db, "nikhil", "desk-light")[-1]["source"] == "system"


def test_toolchain_report_names_every_tool_with_a_fix():
    rep = toolchain.report()
    assert {t["tool"] for t in rep["tools"]} == {"arduino-cli", "node", "avr8js", "solidcraft", "claude"}
    assert all(t["ready"] or t["fix"] for t in rep["tools"])


def test_conversations_are_always_on_and_there_is_no_switch(env, monkeypatch):
    db = env
    r = runner.Runner(lambda: db, user="nikhil")
    started = []
    monkeypatch.setattr(r, "run", lambda d, slug, msgs, user=None: started.append(slug))
    thread.queue(db, "nikhil", "desk-light", "is it bright enough?")
    r.tick(db)
    import time
    time.sleep(0.2)
    assert started == ["desk-light"]                                       # no setting needed: a message is picked up
    assert "enabled" not in r.status(db)
    from pathlib import Path
    static = Path(__file__).resolve().parent.parent / "api" / "static"
    for page in ("index.html", "bench.html"):
        text = (static / page).read_text()
        assert "onversations are off" not in text and "conversations on" not in text and "setRunner" not in text, page
    from api import app as viewer
    assert not [r for r in viewer.app.routes if getattr(r, "path", "") == "/runner" and "PUT" in getattr(r, "methods", set())]
