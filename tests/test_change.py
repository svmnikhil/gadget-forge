"""Changing a designed gadget: any request goes to Steve, code prices it, the person accepts, only what it touches reruns."""
import json

import pytest

from conftest import CHOICES
from forge import change, choices, gitops, runner, session, skills, thread
from test_flow import PROMPT, bench_submission, env, run_to_electrical, wire_then_code  # noqa: F401
from bodyhelp import acceptance, body_submission

WALLS = {"kind": "choice", "decision": "wall", "option": "grid", "what_changes": "the shell's walls become an open grid",
         "keep": ["Sits in front of you, seen from the front."], "plain": "I'll give it grid walls so you can see the parts inside."}


def landed(db):
    first = session.start(db, PROMPT, "nikhil")
    run_to_electrical(db, first["jobId"])
    assert wire_then_code(db, first["jobId"], bench_submission())["state"] == "done"
    db.messages.delete_many({})
    return first


def test_a_request_the_stage_cannot_do_is_priced_by_code_and_changes_only_what_it_touches(env):
    db = env
    slug = landed(db)["slug"]
    mid = thread.queue(db, "nikhil", slug, "I want to see the electronics through the walls")
    t = change.triage_brief(db, "nikhil", slug)
    assert t["ok"] and t["they_said"] == "I want to see the electronics through the walls" and t["message_id"] == str(mid)
    wall = next(d for d in t["current_choices"] if d["id"] == "wall")
    assert wall["picked"] == "solid" and "grid" in [o["id"] for o in wall["options"]]
    assert "change-triage" in t["skills_given"] and "smallest thing" in t["role_instructions"]
    assert t["stages"]["body_bench"]["who"] == "Archie"

    r = change.propose(db, "nikhil", slug, WALLS)
    assert r["proposed"] and r["reruns"] == ["Body", "Final review"]
    assert r["kept"] == ["Goal spec", "Power calculations", "Wiring", "Firmware"]
    card = db.messages.find_one({"kind": "proposal"})
    assert card["changeId"] and change.card(db, card["changeId"])["to"] == "Grid walls"
    assert change.card(db, card["changeId"])["said"] == "I want to see the electronics through the walls"   # their words, not a retelling

    a = change.accept(db, r["changeId"])
    assert a["accepted"] and a["reruns"] == ["body_bench", "acceptance"]
    job = session._job(db, a["jobId"])
    assert job["kind"] == "evolve" and {g["gateId"]: g["status"] for g in job["gates"]}["firmware_bench"] == "verified"
    kept = db.actions.find_one({"jobId": job["_id"], "gateId": "electrical_bench", "kind": "gate", "passed": True})
    assert kept["output"].startswith("kept: the change does not touch it")          # code checked it again; nobody redid it
    b = session.brief(db, a["jobId"])
    assert b["gate"] == "body_bench"
    order = b["change_order"]["orders"][0]
    assert order["the_person_said"] == "I want to see the electronics through the walls"
    assert order["choice"] == {"question": "What kind of walls should the shell have?", "was": "Solid walls", "now": "Grid walls"}
    assert order["must_still_hold"] == WALLS["keep"]
    ddir = gitops.design_dir("nikhil", slug)
    assert choices.setting(ddir, "wall") == "grid" and choices.picks(ddir)["changed"][0]["from"] == "solid"
    assert choices.setting(ddir, "power") == "usb"                                     # the other choices stand
    assert "forge_brief" in db.messages.find_one({"source": "system", "status": "queued"})["text"]
    learnt = db.learnings.find_one({"kind": "change"})
    assert learnt["outcome"] == "accepted" and learnt["said"].startswith("I want to see")
    assert change.triage_brief(db, "nikhil", slug)["how_requests_were_read_before"][0]["outcome"] == "accepted"

    r = session.submit(db, a["jobId"], "body_bench", body_submission())
    assert r["passed"] and r["state"] == "review_pending"
    assert "change_order" in session.brief(db, a["jobId"], reviewer=True)                # the reviewer judges the change too
    assert session.submit(db, a["jobId"], "acceptance", acceptance(db, a["jobId"]))["state"] == "awaiting_merge"


def test_a_power_change_reruns_from_the_goal_spec_and_an_offer_is_checked(env):
    db = env
    slug = landed(db)["slug"]
    thread.queue(db, "nikhil", slug, "make it run off batteries")
    power = {"kind": "choice", "decision": "power", "option": "cells", "what_changes": "AA cells power it",
             "plain": "It will run on AA batteries; that adds about $4.50."}
    assert change.propose(db, "nikhil", slug, power)["reruns"][0] == "Goal spec"
    assert "already their choice" in change.propose(db, "nikhil", slug, {**power, "option": "usb"})["reason"]
    assert "decision must be one of" in change.propose(db, "nikhil", slug, {**power, "decision": "colour"})["reason"]
    assert "option must be one of" in change.propose(db, "nikhil", slug, {**power, "option": "solar"})["reason"]
    assert "over 40 words" in change.propose(db, "nikhil", slug, {**power, "plain": "word " * 41})["reason"]
    stage = {"kind": "stage", "stage": "firmware_bench", "what_changes": "debounce the button longer",
             "plain": "I'll have the button ignore bounces for longer."}
    s = change.propose(db, "nikhil", slug, stage)
    assert s["reruns"] == ["Firmware", "Body", "Final review"]
    assert db.changes.count_documents({"status": "proposed"}) == 1                     # a new proposal replaces the last
    assert not change.accept(db, db.changes.find_one({"order.kind": "choice"})["_id"])["accepted"]
    d = change.decline(db, s["changeId"])
    assert d["declined"] and db.learnings.find_one({"kind": "change"})["outcome"] == "declined"
    assert db.jobs.count_documents({"kind": "evolve"}) == 0                             # declining changes nothing


def test_a_new_option_joins_the_offer_when_none_is_what_they_asked_for(env):
    db = env
    slug = landed(db)["slug"]
    thread.queue(db, "nikhil", slug, "put it on the wall")
    wall_mount = {"id": "wall", "name": "On the wall", "line": "Hangs on a wall at eye level.", "extra_cost_cad": 0,
                  "sets": {"place": "wall", "seen_from": "front"}}
    r = change.propose(db, "nikhil", slug, {"kind": "choice", "decision": "place", "new_option": wall_mount,
                                             "what_changes": "it hangs on a wall", "plain": "I'll make it hang on the wall."})
    assert r["proposed"] and r["reruns"][0] == "Goal spec"
    a = change.accept(db, r["changeId"])
    ddir = gitops.design_dir("nikhil", slug)
    place = next(d for d in choices.offered(ddir)["decisions"] if d["id"] == "place")
    added = next(o for o in place["options"] if o["id"] == "wall")
    assert added["added_later"] and not added["recommended"] and choices.setting(ddir, "place") == "wall"
    assert session.brief(db, a["jobId"])["gate"] == "goal_spec"


def test_a_stopped_first_design_takes_a_change_in_place_with_fresh_tries(env, monkeypatch):
    db = env
    first = session.start(db, PROMPT, "nikhil")
    run_to_electrical(db, first["jobId"])
    jid = first["jobId"]
    for _ in range(4):
        session.submit(db, jid, "electrical_bench", bench_submission("1"))
    assert session.status(db, jid)["status"] == "failed"
    r = change.change_choice(db, "nikhil", first["slug"], "place", "shelf")          # the person picks it themselves
    assert r["changed"] and r["jobId"] == jid                                         # same job: no version yet to change
    job = session._job(db, jid)
    assert job["status"] == "running" and session.brief(db, jid)["gate"] == "goal_spec"
    assert session.brief(db, jid)["attempt"] == 1
    for g in ("goal_spec", "physics_calcs"):
        assert db.actions.find_one({"jobId": job["_id"], "gateId": g, "reopened": True})
    run_to_electrical(db, jid)
    b = session.brief(db, jid)
    assert b["gate"] == "electrical_bench" and b["attempt"] == 1                     # wiring gets a full set of tries again
    assert db.changes.find_one()["by"] == "person" and not db.messages.find_one({"kind": "proposal"})


def test_nothing_changes_while_the_first_choices_are_being_made(env):
    db = env
    pytest.importorskip("mongomock")
    from forge import ledger
    j = session.start(db, PROMPT, "nikhil")
    ledger.set_job(db, session._job(db, j["jobId"])["_id"], status="awaiting_choices")
    thread.queue(db, "nikhil", j["slug"], "smaller please")
    assert not change.triage_brief(db, "nikhil", j["slug"])["ok"]
    assert not change.propose(db, "nikhil", j["slug"], WALLS)["proposed"]


def test_the_window_crew_can_triage_ask_and_propose_but_never_accept():
    allowed = runner.ALLOWED
    assert {"forge_triage", "forge_propose_change", "forge_ask"} <= set(allowed)
    assert "forge_choose" not in allowed and "forge_triage" in runner.HEADLESS_RULES
    assert "never answer that you cannot" in runner.HEADLESS_RULES and "forge_ask" in runner.HEADLESS_RULES
    assert not skills.problems()
    assert json.dumps(change.ChangeOrder.model_json_schema())
