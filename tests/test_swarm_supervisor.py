"""Slice 5: the supervisor. A fake `claude` stands in for Claude Code; nothing here proves what the real one
enforces (scripts/sw1_profile_probe.py does that on the Mac)."""
import json
import os
import stat
import subprocess
import threading
import time

import mongomock
import pytest

from forge import runner
from swarm import gate as gate_mod
from swarm import queue, supervisor
from swarm.supervisor import SwarmError

FAKE = """#!/bin/sh
# stands in for Claude Code: records how it was called, then plays the part FAKE_MODE names
printf '%s\\n' "$@" > "$FAKE_OUT/args"
pwd > "$FAKE_OUT/cwd"
env > "$FAKE_OUT/env"
echo '{"type":"system","subtype":"init","session_id":"sess-1"}'
case "$FAKE_MODE" in
  hang) sleep 30;;
  signed_out) echo '{"type":"result","is_error":true,"result":"Invalid API key. Please run /login"}'; exit 1;;
  edit) echo 'def triple(x):' > triple.py; echo '    return x * 3' >> triple.py;;
esac
echo '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"mcp__gadgetforge__swarm_brief","input":{}}]}}'
echo '{"type":"result","is_error":false,"result":"done","num_turns":3,"total_cost_usd":0.2}'
"""
ACC = {"test": "tests/acceptance/test_w.py", "environment": "unit", "source": "def test_w():\n    assert True\n"}


def git(repo, *args):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def world(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / ".gitignore").write_text(".env\n.loop/\ndata/\n")
    (repo / "code.py").write_text("X = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    (repo / ".env").write_text("HF_TOKEN=hf_this_is_the_secret\n")
    b, out = tmp_path / "bin", tmp_path / "out"
    b.mkdir(), out.mkdir()
    f = b / "claude"
    f.write_text(FAKE)
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{b}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_OUT", str(out))
    monkeypatch.setenv("FAKE_MODE", "plain")
    monkeypatch.setattr(supervisor, "TURNS", tmp_path / "turns")
    step0 = tmp_path / "step0.json"
    step0.write_text(json.dumps({"models": {"claude-fable-5-2": {"ok": True, "answeredBy": ["claude-fable-5-2"]}}}))
    probe = tmp_path / "probe.json"
    probe.write_text(json.dumps({"passed": True}))
    db = mongomock.MongoClient().forge
    sup = supervisor.Supervisor(lambda: db, repo=repo, worktrees=repo / ".loop" / "worktrees", step0=step0, probe=probe,
                                gate=gate_mod.SessionGate(), quiet_s=600, cap_s=900,
                                after=lambda db, it, turn: None,   # judging is slice 6; tested in test_swarm_tools
                                plans=False)
    return type("W", (), {"db": db, "sup": sup, "repo": repo, "out": out, "step0": step0, "tmp": tmp_path})


def item(db, status="queued", element="platform", **kw):
    it = queue.create(db, **{"title": "a change", "element": element, "files": ["triple.py"], "acceptance": dict(ACC), **kw})
    for s in {"queued": [], "designed": ["designed"], "examined": ["designed", "examined"]}[status]:
        queue.transition(db, it["_id"], s)
    return db.work_items.find_one({"_id": it["_id"]})


def submits(sup, db, to):
    """Make the fake session 'submit': move the item as the swarm_submit tool would, while the turn runs."""
    real = sup._drive

    def drive(db_, cmd, cwd, d, turn_id, item_id):
        out = real(db_, cmd, cwd, d, turn_id, item_id)
        for s in to:
            queue.transition(db_, item_id, s)
        db_.work_items.update_one({"_id": item_id}, {"$set": {"lease": None}})
        return out
    sup._drive = drive


def args(w):
    return (w.out / "args").read_text().splitlines()


# -- what a session is given -------------------------------------------------------------------------------

@pytest.mark.parametrize("agent", ["conductor", "examiner", "platform", "viewer", "shell", "catalogue"])
def test_no_agent_gets_a_shell_a_resume_or_any_tool_but_the_swarms(agent, tmp_path):
    cmd = supervisor.command(agent, "p", tmp_path / "mcp.json", "claude-fable-5-2", claude="claude")
    tools = cmd[cmd.index("--tools") + 1].split(",")
    allowed = cmd[cmd.index("--allowedTools") + 1].split(",")
    denied = cmd[cmd.index("--disallowedTools") + 1].split(",")
    assert "Bash" not in tools + allowed and "Bash" in denied
    assert "--restricted" in cmd and "--strict-mcp-config" in cmd and "--no-session-persistence" in cmd
    assert cmd[cmd.index("--permission-prompts") + 1] == "none"
    assert "--resume" not in cmd and "--continue" not in cmd and "--dangerously-skip-permissions" not in cmd
    assert [t for t in allowed if t.startswith("mcp__")] == [f"mcp__gadgetforge__{t}" for t in supervisor.SWARM_TOOLS]
    assert "mcp__gadgetforge__forge_merge" in denied and "WebFetch" not in tools and "WebFetch" in denied
    writes = agent in ("platform", "viewer", "shell", "catalogue")
    assert ("Edit" in tools) == writes and ("Edit" in denied) != writes


def test_the_corpus_agent_is_not_started_in_sw1(tmp_path):
    with pytest.raises(SwarmError):
        supervisor.command("corpus", "p", tmp_path / "mcp.json", "claude-fable-5-2")


def test_model_follows_the_grade_and_moves_up_after_two_counted_failures():
    base = {"element": "viewer", "files": ["api/static/index.html"], "attempts": []}
    assert supervisor.model_for({**base, "complexity": "routine"}, "viewer") == "claude-sonnet-5-5"
    assert supervisor.model_for({**base, "complexity": "standard"}, "viewer") == "claude-opus-5-5"
    assert supervisor.model_for({**base, "complexity": "hard"}, "viewer") == "claude-fable-5-2"
    for agent in ("conductor", "examiner"):
        assert supervisor.model_for({**base, "complexity": "routine"}, agent) == "claude-fable-5-2"
    fail = {"counts": True, "model": "claude-sonnet-5-5"}
    fault = {"counts": False, "model": "claude-sonnet-5-5"}
    assert supervisor.model_for({**base, "complexity": "routine", "attempts": [fail, fault, fault]}, "viewer") == "claude-sonnet-5-5"
    assert supervisor.model_for({**base, "complexity": "routine", "attempts": [fail, fail]}, "viewer") == "claude-opus-5-5"
    more = [fail, fail, {"counts": True, "model": "claude-opus-5-5"}, {"counts": True, "model": "claude-opus-5-5"}]
    assert supervisor.model_for({**base, "complexity": "routine", "attempts": more}, "viewer") == "claude-fable-5-2"


def test_anything_touching_the_ruler_runs_on_the_hard_model():
    assert supervisor.model_for({"element": "evaluation", "files": ["swarm/checks.py"], "complexity": "routine",
                                 "attempts": []}, "platform") == "claude-fable-5-2"
    assert supervisor.model_for({"element": "platform", "files": ["evaluation/sets/tier1.json"], "complexity": "routine",
                                 "attempts": []}, "platform") == "claude-fable-5-2"


# -- starting ------------------------------------------------------------------------------------------------

def test_the_swarm_starts_paused_and_will_not_start_without_the_required_model(world):
    w = world
    item(w.db)
    assert w.sup.tick(w.db) is None and not w.db.swarm_turns.find_one()
    w.step0.write_text(json.dumps({"models": {"claude-fable-5-2": {"ok": True, "answeredBy": ["claude-opus-5-5"]}}}))
    with pytest.raises(SwarmError):
        w.sup.set_enabled(w.db, True)
    w.step0.unlink()
    with pytest.raises(SwarmError):
        w.sup.set_enabled(w.db, True)
    w.step0.write_text(json.dumps({"models": {"claude-fable-5-2": {"ok": True, "answeredBy": ["claude-fable-5-2"]}}}))
    w.sup.probe.write_text(json.dumps({"passed": False}))
    with pytest.raises(SwarmError, match="profile probe did not pass"):
        w.sup.set_enabled(w.db, True)
    assert not w.sup.enabled(w.db) and w.sup.status(w.db)["canStart"] is False


# -- turns ---------------------------------------------------------------------------------------------------

def test_a_design_turn_is_a_fresh_session_on_the_hard_model_in_a_copy_without_secrets(world, monkeypatch):
    w = world
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-be-used")
    it = item(w.db, complexity="routine")
    w.sup.set_enabled(w.db, True)
    submits(w.sup, w.db, ["designed"])
    turn = w.sup.tick(w.db)
    assert turn["status"] == "done" and turn["agent"] == "conductor" and turn["model"] == "claude-fable-5-2"
    assert turn["tools"][0]["name"] == "swarm_brief" and turn["costEstimateUsd"] == 0.2
    a = args(w)
    assert a[a.index("--model") + 1] == "claude-fable-5-2" and "--resume" not in a
    cwd = (w.out / "cwd").read_text().strip()
    assert cwd.endswith(".loop/worktrees/_read") and os.path.exists(os.path.join(cwd, "code.py"))
    assert not os.path.exists(os.path.join(cwd, ".env")), "the session's folder must not hold the secrets file"
    assert "ANTHROPIC_API_KEY" not in (w.out / "env").read_text()
    assert "hf_this_is_the_secret" not in json.dumps(turn, default=str)
    log = w.tmp / "turns" / turn["_id"]
    assert {p.name for p in log.iterdir()} >= {"prompt.txt", "command.json", "stream.jsonl", "result.json", "mcp.json"}
    assert w.db.work_items.find_one({"_id": it["_id"]})["status"] == "designed"
    assert w.sup.current is None and w.sup.gate.state()["running"] is None


def test_a_build_turn_works_in_its_own_worktree_and_code_makes_the_commit(world, monkeypatch):
    w = world
    monkeypatch.setenv("FAKE_MODE", "edit")
    it = item(w.db, "examined", complexity="standard")
    w.sup.set_enabled(w.db, True)
    submits(w.sup, w.db, ["building", "checking"])
    turn = w.sup.tick(w.db)
    now = w.db.work_items.find_one({"_id": it["_id"]})
    assert turn["agent"] == "platform" and turn["model"] == "claude-opus-5-5" and turn["commit"]
    assert now["branch"] == f"swarm/{it['_id']}" and now["target"] == "main" and now["status"] == "checking"
    assert now["base"] == git(w.repo, "rev-parse", "main")
    assert git(w.repo, "show", f"{now['branch']}:triple.py").startswith("def triple")
    assert not (w.repo / "triple.py").exists() and git(w.repo, "status", "--short") == "", "main is untouched"
    assert (w.out / "cwd").read_text().strip().endswith(f".loop/worktrees/{it['_id']}")
    assert git(w.repo, "log", "-1", "--format=%an", now["branch"]) == "Gadget Forge swarm"
    supervisor.drop_worktree(now, w.repo, w.repo / ".loop" / "worktrees")
    assert not (w.repo / ".loop" / "worktrees" / it["_id"]).exists()
    assert git(w.repo, "rev-parse", now["branch"]) == turn["commit"], "the branch stays as the record"


def test_the_after_hook_sees_the_item_once_the_turn_has_submitted(world):
    w, seen = world, []
    w.sup.after = lambda db, it, turn: seen.append((it["status"], turn["status"]))
    item(w.db)
    w.sup.set_enabled(w.db, True)
    submits(w.sup, w.db, ["designed"])
    w.sup.tick(w.db)
    assert seen == [("designed", "done")]


def test_a_turn_that_ends_without_submitting_is_a_stall_and_the_second_blocks_the_item(world):
    w = world
    it = item(w.db, "examined")
    w.sup.set_enabled(w.db, True)
    first = w.sup.tick(w.db)
    now = w.db.work_items.find_one({"_id": it["_id"]})
    assert first["status"] == "done" and "ended without submitting" in now["decisions"][-1]["what"]
    assert now["status"] == "examined" and now["stalls"] == 1 and now["lease"] is None
    w.sup.tick(w.db)
    now = w.db.work_items.find_one({"_id": it["_id"]})
    assert now["status"] == "blocked" and now["blockedOn"] == "director"
    assert w.sup.tick(w.db) is None, "a blocked item is not picked up again"


def test_a_turn_that_goes_quiet_is_stopped_and_counted(world, monkeypatch):
    w = world
    monkeypatch.setenv("FAKE_MODE", "hang")
    w.sup.quiet_s = 1
    it = item(w.db)
    w.sup.set_enabled(w.db, True)
    t0 = time.time()
    turn = w.sup.tick(w.db)
    assert turn["status"] == "stalled" and "went quiet" in turn["why"] and time.time() - t0 < 15
    now = w.db.work_items.find_one({"_id": it["_id"]})
    assert now["status"] == "queued" and now["stalls"] == 1 and now["lease"] is None


def test_a_signed_out_claude_code_pauses_the_swarm(world, monkeypatch):
    w = world
    monkeypatch.setenv("FAKE_MODE", "signed_out")
    item(w.db)
    w.sup.set_enabled(w.db, True)
    turn = w.sup.tick(w.db)
    assert turn["status"] == "error" and not w.sup.enabled(w.db)
    assert "login" in w.db.settings.find_one({"_id": "swarm"})["pausedWhy"].lower()


def test_an_element_with_no_agent_yet_is_blocked_not_run(world):
    w = world
    it = item(w.db, "examined", element="electrical_firmware")
    w.sup.set_enabled(w.db, True)
    assert w.sup.tick(w.db) is None
    now = w.db.work_items.find_one({"_id": it["_id"]})
    assert now["status"] == "blocked" and now["blockedOn"] == "dependency"


# -- one session at a time -----------------------------------------------------------------------------------

def test_no_swarm_turn_starts_while_a_person_is_running_or_waiting(world):
    w = world
    item(w.db)
    w.sup.set_enabled(w.db, True)
    with w.sup.gate.person("desk-light"):
        assert w.sup.tick(w.db) is None and not w.db.swarm_turns.find_one()
    g = gate_mod.SessionGate()
    assert g.try_swarm("W-1")
    held = [g.person("desk-light")]              # kept alive: a collected context manager would let go
    waiting = threading.Thread(target=held[0].__enter__, daemon=True)
    waiting.start()
    time.sleep(0.2)
    assert g.state() == {"running": ["swarm", "W-1"], "peopleWaiting": 1}
    g.release()
    waiting.join(2)
    assert g.state()["running"] == ["person", "desk-light"], "the person goes first once the swarm turn ends"
    assert not g.try_swarm("W-2")


def test_with_a_swarm_turn_running_a_viewer_message_waits_and_then_runs(world, monkeypatch):
    w, order = world, []
    monkeypatch.setattr(gate_mod, "GATE", w.sup.gate)
    r = runner.Runner(lambda: w.db, user="nikhil")
    monkeypatch.setattr(r, "_run", lambda db, slug, msgs: order.append("person"))
    assert w.sup.gate.try_swarm("W-1")
    t = threading.Thread(target=r.run, args=(w.db, "desk-light", []), daemon=True)
    t.start()
    time.sleep(0.2)
    assert order == [] and w.sup.gate.state()["peopleWaiting"] == 1
    order.append("swarm turn ends")
    w.sup.gate.release()
    t.join(2)
    assert order == ["swarm turn ends", "person"] and w.sup.gate.state()["running"] is None


# -- keeping itself going ------------------------------------------------------------------------------------

def test_when_the_queue_runs_dry_the_conductor_gets_a_planning_turn(world):
    w = world
    w.sup.plans = True
    w.sup.set_enabled(w.db, True)
    turn = w.sup.tick(w.db)
    plan = w.db.work_items.find_one({"kind": "plan"})
    assert turn["agent"] == "conductor" and turn["item"] == plan["_id"] and turn["model"] == "claude-fable-5-2"
    queue.release(w.db, plan["_id"], "out_of_budget", "nothing to plan") if plan["status"] == "queued" else None
    w.db.work_items.update_many({}, {"$set": {"status": "released", "lease": None}})
    assert w.sup.tick(w.db) is None and "not led to anything landing" in w.sup.status(w.db)["idleWhy"]
    assert w.db.work_items.count_documents({"kind": "plan"}) == 1, "it does not plan in a loop"


def test_the_daily_turn_cap_pauses_the_swarm(world):
    w = world
    item(w.db)
    w.sup.set_enabled(w.db, True)
    w.db.settings.update_one({"_id": "swarm"}, {"$set": {"maxTurnsPerDay": 2}})
    w.db.swarm_turns.insert_many([{"_id": f"T{n}", "startedAt": queue.now()} for n in range(2)])
    assert w.sup.tick(w.db) is None and not w.sup.enabled(w.db)
    assert "cap" in w.sup.status(w.db)["pausedWhy"]
    w.sup.set_enabled(w.db, True)
    assert w.sup.status(w.db)["pausedWhy"] is None


def test_when_its_own_code_has_changed_on_disk_the_viewer_restarts_before_the_next_turn(world):
    w, calls = world, []
    w.sup.restart, w.sup.boot = (lambda: calls.append("restart") or "the new code does not import"), git(w.repo, "rev-parse", "HEAD")
    item(w.db)
    w.sup.set_enabled(w.db, True)
    (w.repo / "notes.md").write_text("docs only\n")
    git(w.repo, "add", "-A"); git(w.repo, "commit", "-qm", "docs")
    assert not w.sup.stale(), "a change that is not code this process runs needs no restart"
    (w.repo / "swarm").mkdir()
    (w.repo / "swarm" / "secrets.py").write_text("X = 1\n")
    git(w.repo, "add", "-A"); git(w.repo, "commit", "-qm", "code")
    assert w.sup.stale()
    assert w.sup.tick(w.db) is None and calls == ["restart"]
    assert not w.sup.enabled(w.db) and "could not restart" in w.sup.status(w.db)["pausedWhy"]
    assert not w.db.swarm_turns.find_one(), "no turn runs on stale code"


def test_an_approval_is_carried_out_even_while_the_swarm_is_paused(world, monkeypatch):
    from swarm import apply
    w, done = world, []
    monkeypatch.setattr(apply, "finish_approvals", lambda db, **kw: done.append(sorted(kw)))
    it = item(w.db, "examined")
    for s_ in ("preflight", "building", "checking"):
        queue.transition(w.db, it["_id"], s_)
    queue.transition(w.db, it["_id"], "awaiting_director", what="high urgency: touches a check")
    assert w.sup.tick(w.db) is None and done == [], "not approved: nothing to do"
    apply.approve(w.db, it["_id"])
    assert not w.sup.enabled(w.db) and w.sup.tick(w.db) is None
    assert done == [["repo", "worktrees"]] and w.sup.current is None and w.sup.gate.state()["running"] is None


def test_a_tool_call_records_the_file_it_touched(tmp_path):
    from swarm import supervisor
    assert supervisor.touched({"file_path": str(tmp_path / "api" / "static" / "swarm.html")}, tmp_path) == {
        "path": "api/static/swarm.html", "element": "viewer"}
    assert supervisor.touched({"path": "catalogue/boards"}, tmp_path)["path"] == "catalogue/boards"
    assert supervisor.touched({"file_path": "/etc/passwd"}, tmp_path) == {}, "nothing outside the worktree"
    assert supervisor.touched({"pattern": "token"}, tmp_path) == {} and supervisor.touched(None, tmp_path) == {}
