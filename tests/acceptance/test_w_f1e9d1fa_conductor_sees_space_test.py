"""W-f1e9d1fa: the conductor's brief carries the live Space test's results, read from data/m2a/results.json."""
import json
import os
from datetime import datetime

import mongomock
import pytest

from swarm import queue, tools

ELEMENTS = "elements:\n  platform: {files: ['pkg/**'], tests: []}\n"
PROMPT = "a made-up prompt about a walnut desk lamp"
TOKEN = "hf_" + "MadeUpTokenForThisTestOnly0123456789"
MTIME = 1795000000


def call(space, seed, seconds, error=None):
    return {"sent": {"space": space, "api_name": "/infer", "seed": seed, "prompt": PROMPT,
                     "params": {"steps": 28, "guidance": 3.5, "hf_token": TOKEN}},
            "seconds": seconds, "call_ok": error is None, "call_error": error}


def rows():
    a, b = "acme/depth-space", "other/canny-space"
    return [
        {"space": a, "seed": 1, "file": "/tmp/a1.png", "ok": True, "proportion_error_pct": 4.0,
         "outline_overlap": 0.8, **call(a, 1, 10.0)},
        {"space": a, "seed": 2, "file": "/tmp/a2.png", "ok": True, "proportion_error_pct": 8.0,
         "outline_overlap": 0.6, **call(a, 2, 20.0)},
        {"space": a, "seed": 3, "file": "/tmp/a3.png", "ok": False, "proportion_error_pct": None,
         "outline_overlap": None, "error": "call failed: AppError", "token": TOKEN, **call(a, 3, 3.0, "AppError")},
        # a row as the offline report writes it: no call was made
        {"space": b, "seed": 1, "file": "/tmp/b1.png", "ok": False, "proportion_error_pct": None,
         "outline_overlap": None, "error": "picture missing"},
    ]


@pytest.fixture
def world(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "swarm").mkdir(parents=True)
    (repo / "swarm" / "elements.yaml").write_text(ELEMENTS)
    monkeypatch.setattr(tools, "ROOT", repo)
    monkeypatch.setattr(tools, "NOTEBOOKS", tmp_path / "notebooks")
    db = mongomock.MongoClient().forge
    turns = iter(range(1, 100))

    def brief(agent):
        item = queue.request(db, "look at the Space test")["_id"]
        turn = f"T{next(turns)}"
        queue.take(db, item, turn)
        ctx = {"agent": agent, "item": item, "turn": turn, "repo": repo, "capabilities": ("unit",),
               "worktree": str(repo / ".loop" / "worktrees" / item)}
        out = tools.brief(db, agent, item, ctx)
        assert "refused" not in out, out
        return out

    brief.results = repo / "data" / "m2a" / "results.json"
    return brief


def write(world, text):
    world.results.parent.mkdir(parents=True, exist_ok=True)
    world.results.write_text(text)
    os.utime(world.results, (MTIME, MTIME))


def test_without_a_run_the_brief_says_never_run(world):
    assert world("conductor")["space_test"] == {"state": "never_run"}


def test_a_file_that_cannot_be_read_counts_as_never_run(world):
    write(world, "{ this is not json")
    assert world("conductor")["space_test"] == {"state": "never_run"}


def test_the_conductor_sees_trimmed_rows_and_per_space_means(world):
    before = world("conductor")
    write(world, json.dumps({"render": "/tmp/render.png", "reference_h_over_w": 1.4, "rows": rows()}))
    seen = world("conductor")
    st = seen["space_test"]

    assert st["state"] == "finished"
    when = datetime.fromisoformat(st["modified"])
    assert when.tzinfo is not None and abs(when.timestamp() - MTIME) < 2

    assert [(r["space"], r["seed"]) for r in st["rows"]] == [(r["space"], r["seed"]) for r in rows()]
    allowed = {"space", "seed", "ok", "error", "call_ok", "call_error", "seconds", "proportion_error_pct",
               "outline_overlap", "sent"}
    for r in st["rows"]:
        assert set(r) <= allowed, set(r) - allowed
    first, failed, offline = st["rows"][0], st["rows"][2], st["rows"][3]
    assert first["ok"] is True and first["call_ok"] is True and first["seconds"] == 10.0
    assert first["proportion_error_pct"] == 4.0 and first["outline_overlap"] == 0.8
    assert set(first["sent"]) == {"api_name", "params"} and first["sent"]["api_name"] == "/infer"
    assert first["sent"]["params"] == {"steps": 28, "guidance": 3.5}
    assert failed["call_ok"] is False and failed["call_error"] == "AppError" and failed["error"] == "call failed: AppError"
    assert offline["error"] == "picture missing" and not offline.get("call_ok") and not offline.get("sent")

    spaces = {s["space"]: s for s in st["spaces"]}
    assert set(spaces) == {"acme/depth-space", "other/canny-space"}
    a, b = spaces["acme/depth-space"], spaces["other/canny-space"]
    assert a["mean_proportion_error_pct"] == pytest.approx(6.0)
    assert a["mean_outline_overlap"] == pytest.approx(0.7)
    assert a["mean_seconds"] == pytest.approx(15.0)
    assert (a["calls_ok"], a["calls"]) == (2, 3)
    assert (b["calls_ok"], b["calls"]) == (0, 1)
    assert b["mean_proportion_error_pct"] is None and b["mean_outline_overlap"] is None and b["mean_seconds"] is None

    # never the prompt, never anything token-like, no picture paths
    text = json.dumps(seen, default=str)
    assert PROMPT not in text and TOKEN not in text and "hf_token" not in text and "/tmp/a1.png" not in text

    # the brief's other keys are as they were
    assert set(seen) == set(before)
    for key in ("you_may_submit", "caps", "elements", "acceptance_tests_live_under", "earlier_designs_refused",
                "waits_for"):
        assert seen[key] == before[key], key


def test_only_the_conductor_is_told(world):
    write(world, json.dumps({"rows": rows()}))
    assert "space_test" not in world("examiner")
    assert "space_test" not in world("platform")
