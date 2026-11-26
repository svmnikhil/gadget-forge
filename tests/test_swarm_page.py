"""Slice 7: what the Swarm page is told, and the director's buttons through the API."""
import json

import mongomock
import pytest

from swarm import queue, views

ACC = {"test": "tests/acceptance/test_w.py", "environment": "unit", "source": "def test_w():\n    assert False\n"}


@pytest.fixture
def db():
    return mongomock.MongoClient().forge


def at(db, status, **fields):
    it = queue.create(db, title="a change", element="viewer", files=["api/static/index.html"], acceptance=dict(ACC))
    for s in ["designed", "examined", "preflight", "building", "checking"]:
        queue.transition(db, it["_id"], s)
    if status != "checking":
        queue.transition(db, it["_id"], status)
    if fields:
        db.work_items.update_one({"_id": it["_id"]}, {"$set": fields})
    return db.work_items.find_one({"_id": it["_id"]})


def test_a_high_urgency_ask_says_what_is_needed_what_changed_why_and_what_is_not_proven(db):
    at(db, "awaiting_director", urgency="high", urgencyReasons=["api/app.py: removes a check (an assert or raise)"],
       lastCheck={"verdict": "fault", "summary": "FAULT at acceptance", "unavailable": ["acceptance:mac"]},
       handoff={"result": "removed the old guard", "concerns": "the Mac path was never run", "deviations": "none"})
    o = views.overview(db)
    ask = o["needsYou"][0]
    assert ask["canApprove"] and not ask["canUnblock"] and "Approve or reject" in ask["need"]
    assert ask["changed"] == ["api/static/index.html"] and "removes a check" in ask["why"][0]
    assert ask["proves"] == ["FAULT at acceptance"] and ask["result"] == "removed the old guard"
    assert ask["notProven"] == ["acceptance test needs mac; it was not run", "not confirmed by a print or the bench",
                                "the Mac path was never run"]
    assert ask["word"] == "unchecked"


def test_an_item_blocked_on_a_secret_shows_under_needs_you_with_what_is_needed(db):
    it = queue.create(db, title="run the Space test", element="shell", files=["scripts/m2a_space_test.py"], acceptance=dict(ACC))
    queue.block(db, it["_id"], "secret", "the Hugging Face token has not been typed in")
    ask = views.overview(db)["needsYou"][0]
    assert ask["need"] == "A token typed into Gadget Forge" and ask["canUnblock"] and not ask["canApprove"]
    assert "Hugging Face token" in ask["why"][0]


def test_the_four_words_and_the_two_statuses_are_kept_apart(db):
    passed = {"verdict": "pass", "unavailable": [], "summary": "PASS 133 tests"}
    assert views.word(at(db, "applied", lastCheck=passed)) == "checked"
    assert views.word(at(db, "checking")) == "unchecked"
    assert views.word(at(db, "checking", lastCheck={"verdict": "fail"})) == "refuted"
    assert views.word(at(db, "released")) == "dead"
    done = at(db, "applied", lastCheck=passed, applyCommit="abc1234")
    r = views.row(done)
    assert r["word"] == "checked" and r["confirmedByHand"] is False and r["canUndo"] is True
    db.work_items.update_one({"_id": done["_id"]}, {"$push": {"evidence": {"kind": "print", "ref": "coupon fits"}}})
    r = views.row(db.work_items.find_one({"_id": done["_id"]}))
    assert r["word"] == "checked" and r["confirmedByHand"] is True
    assert views.confirmed_by_hand(at(db, "checking", lastCheck={"verdict": "fail"})) is False


def test_the_queue_is_grouped_and_serialises(db):
    at(db, "checking"), at(db, "awaiting_director"), at(db, "applied", applyCommit="abc")
    queue.request(db, "take the tray out of the user's path")
    o = views.overview(db, {"enabled": False})
    assert [len(o["queue"][k]) for k in ("waiting", "working", "landed", "closed")] == [1, 1, 1, 0]
    assert o["epoch"] is None and o["brakes"] == [] and json.dumps(o, default=str)


def test_the_api_starts_paused_takes_a_request_and_refuses_what_the_queue_refuses(monkeypatch):
    monkeypatch.setenv("MONGODB_URI", "mongomock://x")
    from fastapi.testclient import TestClient

    from api import app as api_app
    db = mongomock.MongoClient().forge
    monkeypatch.setattr(api_app, "_db", db)
    monkeypatch.setattr(api_app, "SUPERVISOR", None)
    c = TestClient(api_app.app)
    s = c.get("/swarm").json()
    assert s["status"]["enabled"] is False and s["needsYou"] == []
    assert c.post("/swarm/requests", json={"text": ""}).status_code == 409
    made = c.post("/swarm/requests", json={"text": "a token field on the bench page"}).json()
    assert made["status"] == "queued" and made["source"] == "director"
    assert c.get("/swarm").json()["queue"]["waiting"][0]["id"] == made["_id"]
    assert c.get(f"/swarm/items/{made['_id']}").json()["item"]["request"] == "a token field on the bench page"
    assert c.post(f"/swarm/items/{made['_id']}/approve").status_code == 409, "nothing is waiting for approval"
    assert c.post(f"/swarm/items/{made['_id']}/undo").status_code == 409
    assert c.post(f"/swarm/items/{made['_id']}/reject", json={"text": "no"}).status_code == 409
    assert c.get("/swarm/items/W-nope").status_code == 404
    assert c.post(f"/swarm/items/{made['_id']}/requeue", json={"text": ""}).status_code == 409, "it is not dead"
    queue.take(db, made["_id"], "T")
    queue.release(db, made["_id"], "missing_dependency", "needs the store first")
    again = c.post(f"/swarm/items/{made['_id']}/requeue", json={"text": "the store has landed"}).json()
    assert again["status"] == "queued" and again["request"].endswith("From the director: the store has landed")
    assert c.get("/swarm.html").status_code == 200 and "Your OK is needed" in c.get("/swarm.html").text
    assert 'href="/swarm.html"' in c.get("/").text or 'href="/swarm.html"' in c.get("/index.html").text


def test_the_swarm_page_is_the_live_map_and_every_control_still_has_a_home():
    """The old list page is gone; the map, the overlay for decisions and the drawer hold everything it did."""
    from pathlib import Path
    static = Path(__file__).resolve().parents[1] / "api" / "static"
    page, script = (static / "swarm.html").read_text(), (static / "swarm-map.js").read_text()
    for part in ('id="war"', 'id="wgrid"', 'id="w-you"', 'id="w-agents"', 'id="w-code"', 'id="w-goals"', 'id="w-res"',
                 'id="w-spine"', 'id="w-tick"', 'id="okwrap"', 'id="drawer"', 'src="/swarm-map.js"'):
        assert part in page, part
    for home in ('id="decisions"', 'id="stuck"', 'id="req"', 'id="send"', 'id="brief"', 'id="queue"', 'id="turns"',
                 'id="detail"', 'id="switch"', 'id="b-replay"'):
        assert home in page, f"{home} has no home on the new page"
    for action in ("decide(", "answer(", "unstick(", "undo(", "again(", "/swarm/turn/stop", "/swarm/requests", "/swarm/seen"):
        assert action in page, f"{action} is no longer on the page"
    assert "<h2>Decisions for you" not in page, "the old list page's sections are gone"
    assert "EventSource('/swarm/events')" in script and "/swarm/events/history" in script
    for kind in ("turn_started", "turn_ended", "tool", "check_started", "check", "verdict", "moved", "asked", "decided",
                 "paused", "switched", "db"):
        assert f"case '{kind}'" in script, f"the map does not draw {kind}"


def test_the_feed_routes_exist():
    from api.app import app
    paths = {r.path for r in app.routes}
    assert "/swarm/events" in paths and "/swarm/events/history" in paths
