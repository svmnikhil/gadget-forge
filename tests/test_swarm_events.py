"""The live feed behind the Swarm page: what is recorded, in what order, and what never is."""
import json

import mongomock
import pytest

from swarm import checks, events, queue


@pytest.fixture
def db():
    return mongomock.MongoClient().forge


def kinds(db):
    return [(e["kind"], e.get("who"), e.get("to")) for e in events.after(db)]


def test_an_event_holds_names_and_paths_and_never_a_credential(db):
    events.emit(db, "tool", "viewer", to="viewer", item="W-1", name="Read", path="api/static/swarm.html")
    events.emit(db, "tool", "viewer", to="viewer", name="Read", path="hf_" + "a" * 34)
    events.emit(db, "paused", "supervisor", why="x" * 900)
    a, b, c = events.after(db)
    assert a["path"] == "api/static/swarm.html" and a["item"] == "W-1" and a["id"] and "T" in a["at"]
    assert "path" not in b, "a token-shaped value is dropped, not stored"
    assert len(c["why"]) == events.MAX_LEN
    assert "hf_" not in json.dumps(events.after(db))


def test_emit_never_raises(db):
    class Broken:
        swarm_events = None
    assert events.emit(Broken(), "tool", "viewer") is None


def test_after_returns_only_what_is_newer_in_order(db):
    for n in range(5):
        events.emit(db, "tool", "viewer", n=n)
    first = events.after(db)
    assert [e["n"] for e in first] == [0, 1, 2, 3, 4]
    assert [e["n"] for e in events.after(db, first[2]["id"])] == [3, 4]
    assert events.latest_id(db) == first[-1]["id"] and events.after(db, events.latest_id(db)) == []
    assert [e["n"] for e in events.after(db, "not-an-id")] == [0, 1, 2, 3, 4]


def test_the_queue_tells_the_feed_when_something_is_asked_and_when_it_moves(db):
    it = queue.request(db, "a token field on the bench page", "director")
    queue.block(db, it["_id"], "director", "needs a look")
    queue.unblock(db, it["_id"], "director", "go on")
    seen = events.after(db)
    assert [e["kind"] for e in seen] == ["asked", "moved", "moved"]
    assert seen[0]["who"] == "director" and seen[1]["status"] == "blocked" and seen[1]["on"] == "director"
    assert seen[2]["status"] == "queued" and seen[2]["who"] == "director"
    assert "token field" not in json.dumps(seen), "the words of a request are never in the feed"


def test_each_check_stage_is_told_as_it_gets_its_numbers():
    seen = []
    stages = checks._Stages(lambda name, info: seen.append((name, info)))
    stages["scope"] = {"files": 2, "failed": 0}
    stages["suite"] = {"tests": 380, "failed": 1}
    assert seen == [("scope", {"files": 2, "failed": 0}), ("suite", {"tests": 380, "failed": 1})] and len(stages) == 2
    broken = checks._Stages(lambda *a: 1 / 0)
    broken["scope"] = {}                       # a watcher that breaks must not break the checks
    assert "scope" in broken


def test_the_database_tap_counts_reads_and_writes_by_collection():
    class Cmd:
        def __init__(self, name, coll):
            self.command_name, self.command = name, {name: coll}
    tap = events.DbTap()
    for name, coll in [("find", "work_items"), ("find", "work_items"), ("update", "work_items"), ("insert", "swarm_turns"),
                       ("find", "swarm_events"), ("ping", 1), ("find", "system.views")]:
        tap.started(Cmd(name, coll))
    assert tap.drain() == {"work_items": {"r": 2, "w": 1}, "swarm_turns": {"r": 0, "w": 1}}
    assert tap.drain() == {}


def test_the_stream_sends_new_events_and_database_activity(db):
    events.emit(db, "tool", "viewer", n=0)                     # before the page connected: not sent
    beats = []

    def sleep(_):
        if not beats:
            events.emit(db, "tool", "viewer", n=1)
        beats.append(1)
    out = list(events.stream(db, stop=lambda: len(beats) >= 2, sleep=sleep))
    data = [json.loads(line.split("data: ", 1)[1]) for line in out if "data: " in line]
    assert [d["n"] for d in data if d["kind"] == "tool"] == [1]
    assert out[0].startswith("retry:") and any(line.startswith("id: ") for line in out)


def test_history_is_one_turns_events_or_everything_since(db):
    events.emit(db, "tool", "viewer", turn="T-1")
    events.emit(db, "tool", "shell", turn="T-2")
    assert [e["who"] for e in events.history(db, turn="T-2")] == ["shell"]
    assert len(events.history(db, since=queue.now().replace(year=2000))) == 2
