"""The scorecard and the epoch boundary: numbers counted by code, a start and an end that code marks, and three
decisions that are the director's."""
from datetime import timedelta

import mongomock
import pytest

from swarm import apply, epoch, events, queue, scorecard


@pytest.fixture
def db():
    return mongomock.MongoClient().forge


def item(db, status="done", element="platform", notice=None, attempts=(), apply_commit="abc1234", revert=None,
         env="unit", evidence=(), step=None, at=None, **kw):
    it = queue.request(db, "something", "plan")
    upd = {"status": status, "element": element, "notice": notice, "attempts": list(attempts),
           "applyCommit": apply_commit, "revertCommit": revert, "step": step, "evidence": list(evidence),
           "acceptance": {"environment": env, "test": "tests/x.py", "source": ""}, "updatedAt": at or queue.now(), **kw}
    db.work_items.update_one({"_id": it["_id"]}, {"$set": upd})
    return db.work_items.find_one({"_id": it["_id"]})


def run(verdict, log):
    return {"verdict": verdict, "logRef": log, "at": queue.now()}


def turn(db, cost=0.5, at=None):
    at = at or queue.now()
    db.swarm_turns.insert_one({"agent": "viewer", "startedAt": at, "endedAt": at, "costEstimateUsd": cost, "status": "done"})


def row(card, key):
    return next(r for r in card["rows"] if r["key"] == key)


# -- the scorecard ------------------------------------------------------------------------------------------

def test_each_row_is_counted_and_names_what_it_was_counted_from(db):
    a = item(db, notice="user", attempts=[run("fail", "logs/a1.log"), run("pass", "logs/a2.log")])
    b = item(db, notice="swarm", attempts=[run("pass", "logs/b1.log"), {"verdict": "fault", "logRef": "logs/b0.log"}])
    c = item(db, status="reverted", revert="def5678", attempts=[run("pass", "logs/c1.log")])
    item(db, status="queued", apply_commit=None)
    for _ in range(4):
        turn(db)
    card = scorecard.measure(db)
    assert [r["key"] for r in card["rows"]] == [k for k, _, _ in scorecard.ROWS]
    suite = row(card, "suite_pass")
    assert (suite["num"], suite["den"], suite["value"]) == (3, 4, 0.75), "the fault is left out"
    assert sorted(suite["sources"]["logs"]) == ["logs/a1.log", "logs/a2.log", "logs/b1.log", "logs/c1.log"]
    assert set(suite["sources"]["items"]) == {a["_id"], b["_id"], c["_id"]}
    assert (row(card, "user_noticed")["num"], row(card, "user_noticed")["den"]) == (1, 2)
    assert row(card, "landed_per_turn")["value"] == 0.5 and row(card, "landed_per_turn")["sources"]["turns"] == 4
    assert (row(card, "undone")["num"], row(card, "undone")["den"]) == (1, 3)
    assert row(card, "undone")["better"] == "lower"


def test_a_row_with_nothing_to_count_is_not_measured_never_zero(db):
    card = scorecard.measure(db)
    assert all(r["value"] is None and r["notMeasured"] for r in card["rows"])
    item(db, element="viewer")
    browser = row(scorecard.measure(db), "seen_in_browser")
    assert browser["value"] is None and "browser" in browser["notMeasured"], "no check can open a page yet"
    item(db, element="viewer", env="mac", evidence=[{"kind": "passes_on_target"}])
    assert row(scorecard.measure(db), "seen_in_browser")["value"] == 0.5


def test_compare_and_recommend_use_the_noise_band_and_the_direction(db):
    def card(**values):
        return {"rows": [{"key": k, "label": l, "better": b, "value": values.get(k), "notMeasured": None, "den": 10}
                         for k, l, b in scorecard.ROWS]}
    rows = scorecard.compare(card(suite_pass=0.8, undone=0.1, landed_per_turn=0.3),
                             card(suite_pass=0.9, undone=0.2, landed_per_turn=0.31))
    verdict = {r["key"]: r["verdict"] for r in rows}
    assert verdict == {"suite_pass": "better", "undone": "worse", "landed_per_turn": "same",
                       "user_noticed": "not measured", "seen_in_browser": "not measured"}
    assert scorecard.recommend(rows)["keep"] is False and "taken back out" in scorecard.recommend(rows)["because"]
    assert scorecard.recommend(scorecard.compare(card(), card()))["keep"] is True
    assert scorecard.plain(0.756, "suite_pass") == "76%" and scorecard.plain(None, "undone") == "not measured"


# -- the epoch ----------------------------------------------------------------------------------------------

def test_opening_marks_the_commit_and_measures_and_only_one_is_open(db, tmp_path):
    e = epoch.open(db, "the first concept image", steps=[15, 17], turn_budget=10, cost_budget=5, repo=tmp_path)
    assert e["before"]["rows"] and e["steps"] == [15, 17] and e["verdict"] is None and e["endedAt"] is None
    assert epoch.current(db)["_id"] == e["_id"] and db.swarm_scorecards.count_documents({}) == 1
    with pytest.raises(epoch.EpochError):
        epoch.open(db, "another")
    with pytest.raises(epoch.EpochError):
        epoch.open(mongomock.MongoClient().forge, "  ")
    assert [x["kind"] for x in events.after(db)] == ["epoch_started"]


@pytest.mark.parametrize("how", ["steps", "turns", "cost"])
def test_each_of_the_three_ends(db, how):
    early = queue.now() - timedelta(minutes=5)
    e = epoch.open(db, "target", steps=[15], turn_budget=3, cost_budget=2.0, at=early)
    assert epoch.should_end(db, e) is None
    if how == "steps":
        item(db, step=15)
    elif how == "turns":
        for _ in range(3):
            turn(db, cost=0.1)
    else:
        turn(db, cost=2.5)
    why = epoch.should_end(db, e)
    assert why and {"steps": "landed", "turns": "turns", "cost": "budget"}[how] in why
    ended = epoch.end(db, e, why)
    assert ended["after"]["rows"] and ended["endReason"] == why and ended["recommend"]["keep"] in (True, False)
    assert epoch.should_end(db, ended) is None, "an ended epoch does not end twice"


def test_keep_or_undo_is_the_directors_and_undo_reverts_newest_first(db):
    early = queue.now() - timedelta(minutes=5)
    e = epoch.open(db, "target", at=early)
    first = item(db, at=queue.now() - timedelta(minutes=2))
    second = item(db)
    item(db, at=early - timedelta(hours=1))                        # landed before the epoch: not its to undo
    with pytest.raises(epoch.EpochError):
        epoch.decide(db, e["_id"], True)                            # it has not ended
    epoch.end(db, e, "its turns are used")
    undone = []
    out = epoch.decide(db, e["_id"], False, undo=lambda it: undone.append(it["_id"]))
    assert undone == [second["_id"], first["_id"]] and out["verdict"] == "undone" and out["undone"] is True
    assert epoch.current(db) is None
    with pytest.raises(epoch.EpochError):
        epoch.decide(db, e["_id"], True)                            # decided once

    e2 = epoch.open(db, "next")
    epoch.end(db, e2, "x")
    assert epoch.decide(db, e2["_id"], True)["verdict"] == "kept"


def test_held_changes_get_one_yes_or_no_and_block_the_verdict_until_then(db):
    e = epoch.open(db, "target", at=queue.now() - timedelta(minutes=5))
    a = item(db, status="awaiting_director", held=e["_id"], apply_commit=None,
             urgencyReasons=["swarm/checks.py: changes what the swarm may do without asking"])
    assert [i["_id"] for i in epoch.held(db, e)] == [a["_id"]]
    assert not [i for i in queue.needs_card(db) if i["_id"] == a["_id"]], "a held change gets no card turn"
    with pytest.raises(epoch.EpochError):
        epoch.decide_held(db, e["_id"], True, lambda i: None, lambda i, n: None)   # not ended yet
    epoch.end(db, e, "x")
    with pytest.raises(epoch.EpochError):
        epoch.decide(db, e["_id"], True)
    with pytest.raises(epoch.EpochError):
        epoch.decide_held(db, e["_id"], False, lambda i: None, lambda i, n: None, note=" ")
    said = []
    assert epoch.decide_held(db, e["_id"], True, said.append, lambda i, n: None) == 1 and said == [a["_id"]]
    assert epoch.decide(db, e["_id"], True)["verdict"] == "kept"


def test_the_tripwires(db, tmp_path):
    e = epoch.open(db, "target", at=queue.now() - timedelta(minutes=5), repo=tmp_path)
    assert epoch.tripwire(db, e) is None
    item(db, status="reverted", revert="r1")
    assert epoch.tripwire(db, e) is None, "one undone change is not a tripwire"
    item(db, status="reverted", revert="r2")
    assert "2 changes have been undone" in epoch.tripwire(db, e)


def test_a_falling_row_is_a_tripwire_once_there_is_enough_to_count(db):
    for n in range(6):
        item(db, attempts=[run("pass", f"logs/{n}.log")], at=queue.now() - timedelta(hours=1))
    e = epoch.open(db, "target", at=queue.now() - timedelta(minutes=5))
    assert epoch.tripwire(db, e) is None
    for n in range(4):
        item(db, status="examined", apply_commit=None, attempts=[run("fail", f"logs/f{n}.log")])
    assert "Check runs that passed" in epoch.tripwire(db, e)


def test_the_page_gets_the_epoch_in_plain_values(db):
    assert epoch.view(db) is None
    e = epoch.open(db, "the first concept image", turn_budget=40, at=queue.now() - timedelta(minutes=5))
    item(db, notice="user", plain="A person can pick a concept image.")
    turn(db, cost=1.25)
    v = epoch.view(db)
    assert v["target"] == "the first concept image" and v["ended"] is False and v["used"] == {"turns": 1, "cost": 1.25}
    assert v["landed"][0]["text"] == "A person can pick a concept image." and len(v["rows"]) == 5
    assert all("beforeText" in r and "afterText" in r for r in v["rows"])


def test_a_held_change_waits_without_asking_when_an_epoch_is_open(db, monkeypatch):
    """apply.judge: hold with an open epoch is held; hold with none is asked now."""
    src = open(apply.__file__).read()
    assert "held to the end of the epoch" in src and 'held=open_epoch["_id"]' in src
    it = item(db, status="awaiting_director", apply_commit=None)
    db.work_items.update_one({"_id": it["_id"]}, {"$push": {"decisions": {"$each": [
        {"who": "code", "what": "high urgency (held to the end of the epoch): x", "at": queue.now()},
        {"who": "director", "what": "approved", "at": queue.now()}]}}})
    assert apply.approved(db.work_items.find_one({"_id": it["_id"]})), "a yes to the batch is an approval code carries out"
