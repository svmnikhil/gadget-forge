"""W-48d5d045: the Conductor's brief lists the director's questions, their state and their answers."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import mongomock
import pytest

from swarm import queue, tools

REPO = Path(__file__).resolve().parents[2]
T0 = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)
ANSWER = "Go around the whole bench build.\nLeave nothing out by default."
ACC = {"test": "tests/acceptance/test_hello.py", "environment": "unit", "source": "def test_it():\n    assert True\n"}


def _at(minutes):
    return T0 + timedelta(minutes=minutes)


def _ctx(db, agent, item_id, working=None):
    queue.take(db, item_id, "T-" + item_id, working)
    return {"agent": agent, "item": item_id, "turn": "T-" + item_id, "repo": REPO, "capabilities": ("unit",),
            "worktree": str(REPO)}


@pytest.fixture
def db():
    return mongomock.MongoClient().forge


@pytest.fixture
def world(db):
    """One answered question (the oldest), one ordinary request, one waiting question, and the item being designed."""
    answered = queue.question(db, "What should the first shell go around?", "Lay out the shell around what was chosen.",
                              at=_at(0))["_id"]
    ordinary = queue.request(db, "say hello in the readme", at=_at(1))["_id"]
    waiting = queue.question(db, "Which image Space should draw the concepts?", "Wire the chosen Space in.",
                             at=_at(2))["_id"]
    queue.unblock(db, answered, "director", ANSWER, at=_at(3))
    mine = queue.request(db, "build the scorecard rows", at=_at(4))["_id"]
    return {"answered": answered, "ordinary": ordinary, "waiting": waiting, "mine": mine}


def test_the_conductor_sees_both_questions_with_ids_states_and_the_answer(db, world):
    brief = tools.brief(db, "conductor", world["mine"], _ctx(db, "conductor", world["mine"]))
    assert brief["questions"] == [
        {"id": world["answered"], "question": "What should the first shell go around?", "state": "answered",
         "answer": ANSWER},
        {"id": world["waiting"], "question": "Which image Space should draw the concepts?", "state": "waiting",
         "answer": None},
    ], "exactly the two questions, oldest first; the ordinary requests are not questions"


def test_a_question_the_director_dropped_is_listed_as_dropped(db, world):
    queue.drop(db, world["waiting"], "director", "not now", at=_at(5))
    brief = tools.brief(db, "conductor", world["mine"], _ctx(db, "conductor", world["mine"]))
    assert [(q["id"], q["state"], q["answer"]) for q in brief["questions"]] == [
        (world["answered"], "answered", ANSWER), (world["waiting"], "dropped", None)]


def test_an_answered_question_being_designed_is_listed_too(db, world):
    """Once answered it is an ordinary queued item for the Conductor; it still was a question."""
    brief = tools.brief(db, "conductor", world["answered"], _ctx(db, "conductor", world["answered"]))
    assert [q["id"] for q in brief["questions"]] == [world["answered"], world["waiting"]]
    assert brief["questions"][0]["answer"] == ANSWER


def test_only_the_last_thirty_are_shown_oldest_first(db):
    ids = [queue.question(db, f"Question number {n}?", "do the work", at=_at(n))["_id"] for n in range(33)]
    mine = queue.request(db, "anything", at=_at(40))["_id"]
    brief = tools.brief(db, "conductor", mine, _ctx(db, "conductor", mine))
    assert [q["id"] for q in brief["questions"]] == ids[-30:]
    assert {q["state"] for q in brief["questions"]} == {"waiting"}


def test_with_no_questions_the_list_is_empty_and_the_rest_of_the_brief_is_kept(db):
    mine = queue.request(db, "anything", at=_at(0))["_id"]
    brief = tools.brief(db, "conductor", mine, _ctx(db, "conductor", mine))
    assert brief["questions"] == []
    for kept in ("item", "title", "request", "status", "you_may_submit", "caps", "elements",
                 "acceptance_tests_live_under", "earlier_designs_refused", "waits_for", "landed"):
        assert kept in brief, f"the conductor's brief lost: {kept}"
    assert brief["you_may_submit"] == ["design", "release"]


def test_other_roles_briefs_do_not_gain_the_key(db, world):
    built = queue.create(db, "hello", "platform", ["README.md"], ACC, at=_at(6))["_id"]
    seen = tools.brief(db, "platform", built, _ctx(db, "platform", built))
    assert "refused" not in seen and seen["files_you_may_change"] == ["README.md"], seen
    assert "questions" not in seen, "a builder's brief must not list the director's questions"
    examined = queue.create(db, "hello again", "platform", ["README.md"], ACC, at=_at(7))["_id"]
    seen = tools.brief(db, "examiner", examined, _ctx(db, "examiner", examined))
    assert "refused" not in seen and "questions" not in seen, seen
