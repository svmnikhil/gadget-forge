"""What the director is shown: plain-words cards written by the Examiner beside code's own facts, questions with
options, the brief, and the migration that brings the swarm's earlier work under the new page without changing it."""
import copy
from datetime import timedelta

import mongomock
import pytest

from swarm import director, queue, supervisor, tools, views

ACC = {"test": "tests/acceptance/test_w.py", "environment": "unit", "source": "def test_w():\n    assert False\n"}
CARD = {"headline": "Add a box on the bench page to paste your Hugging Face token.",
        "does": ["A new box on the bench page takes your token.", "The page says set or not set, and never shows it back."],
        "unasked": ["It trims spaces around a pasted token."],
        "look_at": "Nobody has opened the page in a browser yet.",
        "if_yes": "The box appears on the bench page and the Space test can use your token.",
        "if_no": "Nothing changes; say why and it is built again.",
        "recommend": "approve", "because": "The leak test passes and the change is small."}


@pytest.fixture
def db():
    return mongomock.MongoClient().forge


def at(db, status, element="viewer", **fields):
    it = queue.create(db, title="Bench page: token field through swarm/secrets.py", element=element,
                      files=["api/app.py", "api/static/bench.html"], acceptance=dict(ACC))
    walk = ["designed", "examined", "preflight", "building", "checking"]
    for s in walk if status in walk + ["awaiting_director", "applied", "done"] else []:
        queue.transition(db, it["_id"], s)
        if s == status:
            break
    for s in {"awaiting_director": ["awaiting_director"], "applied": ["applied"], "done": ["applied", "observed", "done"]}.get(status, []):
        queue.transition(db, it["_id"], s)
    if fields:
        db.work_items.update_one({"_id": it["_id"]}, {"$set": fields})
    return db.work_items.find_one({"_id": it["_id"]})


def ctx(agent, item_id, turn="T1"):
    return {"agent": agent, "item": item_id, "turn": turn, "capabilities": ("unit",)}


# -- plain words ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "api/app.py has three new routes", "PUT reads the body itself", "It calls `secrets.save`", "W-2a7fe139 has landed",
    "The store_failure path is covered", "bench.html gets a new section", "a dict like {set: false}", ""])
def test_code_words_are_refused(text):
    assert director.plain(text, 200) is not None


@pytest.mark.parametrize("text", [
    "Add a box on the bench page to paste your Hugging Face token.", "It trims spaces around a pasted token.",
    "The lamp must give at least 150 lumens; this raises it to 400.", "Nobody has opened the page in a browser yet."])
def test_plain_sentences_pass(text):
    assert director.plain(text, 200) is None


def test_a_line_that_is_too_long_is_refused():
    assert "limit is 140" in director.plain("word " * 40, 140)


# -- the decision card ---------------------------------------------------------------------------------------

def test_the_examiner_writes_the_card_and_code_writes_the_facts_beside_it(db):
    item = at(db, "awaiting_director", urgency="high", urgencyReasons=["api/app.py: touches how secrets are handled"],
              lastCheck={"verdict": "pass", "summary": "PASS 205 tests in 5 stages", "unavailable": []},
              evidence=[{"kind": "fails_before_build"}], handoff={"result": "GET/PUT/DELETE /secrets/hf-token ..."})
    assert [i["_id"] for i in queue.needs_card(db)] == [item["_id"]]
    assert supervisor.turn_for(item) == ("conductor", None)   # since 2026-11-26 the Conductor writes cards; the Examiner still may
    queue.take(db, item["_id"], "T1")
    c = ctx("examiner", item["_id"])
    seen = tools.brief(db, "examiner", item["_id"], c)
    assert seen["you_may_submit"] == ["card"] and "will not read the code" in seen["write_the_directors_card"]
    assert seen["code_says"]["why"] == ["It handles a secret, such as your token."]
    bad = tools.submit(db, item["_id"], "card", {**CARD, "does": ["api/app.py has GET/PUT/DELETE /secrets/hf-token"]}, c)
    assert "plain words" in bad["refused"] and db.work_items.find_one({"_id": item["_id"]})["card"] is None
    assert "recommend must be" in tools.submit(db, item["_id"], "card", {**CARD, "recommend": "ship it"}, c)["refused"]
    assert tools.submit(db, item["_id"], "card", CARD, c)["accepted"]
    now = db.work_items.find_one({"_id": item["_id"]})
    assert now["status"] == "awaiting_director" and now["lease"] is None and now["card"]["by"] == "examiner"
    assert queue.needs_card(db) == []
    d = views.overview(db)["decisions"][0]
    assert d["headline"] == CARD["headline"] and d["card"]["recommend"] == "approve" and d["cardPending"] is False
    assert d["facts"] == {"why": ["It handles a secret, such as your token."],
                          "checked": ["All 205 automatic tests pass with this change in place.",
                                      "Its own test failed before the change and passes with it."],
                          "notChecked": ["Nobody has looked at the page in a browser."], "filesChanged": 2,
                          "undo": "One click undoes it afterwards."}
    assert "print or the bench" not in str(d["facts"]), "a web page is not asked to be printed"


def test_a_builder_cannot_write_its_own_card_and_a_card_is_only_for_something_waiting(db):
    item = at(db, "awaiting_director")
    queue.take(db, item["_id"], "T1")
    assert "may submit" in tools.submit(db, item["_id"], "card", CARD, ctx("viewer", item["_id"]))["refused"]
    other = at(db, "designed")
    queue.take(db, other["_id"], "T2")
    assert "only for something waiting" in tools.submit(db, other["_id"], "card", CARD, ctx("examiner", other["_id"], "T2"))["refused"]


def test_without_a_card_the_page_still_shows_the_ask_and_says_one_is_coming_then_stops_waiting(db):
    item = at(db, "awaiting_director", plain="The bench page gets a box for your token.", urgencyReasons=[])
    d = views.overview(db)["decisions"][0]
    assert d["card"] is None and d["cardPending"] and d["headline"] == "The bench page gets a box for your token."
    for n in range(2):
        queue.take(db, item["_id"], f"T{n}")
        assert queue.reap(db, at=queue.now() + timedelta(hours=1)) == [(item["_id"], "returned")]
    now = db.work_items.find_one({"_id": item["_id"]})
    assert now["status"] == "awaiting_director" and now["stalls"] == 0, "a failed card turn never stalls or blocks the item"
    assert queue.needs_card(db) == [] and views.overview(db)["decisions"][0]["cardPending"] is False


def test_unchecked_facts_follow_what_the_change_is(db):
    shell = at(db, "awaiting_director", element="shell",
               lastCheck={"verdict": "fault", "summary": "FAULT at acceptance", "unavailable": ["acceptance:live"]})
    f = director.facts(shell)
    assert f["checked"] == ["Every test that can run on this computer passes with this change in place."]
    assert f["notChecked"] == ["Its own test needs the network and your token, so it has not been run.",
                               "Nothing has been printed or tried at the bench."]
    assert director.why_asked({"urgencyReasons": ["x: something new"]}) == ["Code could not class it as low risk."]


# -- questions as choices ------------------------------------------------------------------------------------

def test_a_question_must_offer_choices_and_is_answered_with_one(db, monkeypatch):
    plan = queue.plan_item(db)
    queue.take(db, plan["_id"], "T1")
    c = ctx("conductor", plan["_id"])
    q = {"question": "What should the idea page show now the tray is gone?", "then": "Change the cover tab to match."}
    assert "two to four options" in tools.submit(db, plan["_id"], "plan", {"note": "x", "questions": [q]}, c)["refused"]
    q["options"] = [{"label": "An empty shell tab", "means": "The tab stays and says a shell comes later."},
                    {"label": "Hide the tab", "means": "The tab disappears until shells are built."}]
    q.update({"recommended": 0, "because": "People keep their bearings when a tab does not vanish."})
    worded = {**q, "question": "Should api/static/index.html keep the cover_tab?"}
    assert "plain words" in tools.submit(db, plan["_id"], "plan", {"note": "x", "questions": [worded]}, c)["refused"]
    out = tools.submit(db, plan["_id"], "plan", {"note": "the tray is gone from the user's path", "questions": [q]}, c)
    d = views.overview(db)["decisions"][0]
    assert d["kind"] == "question" and d["headline"] == q["question"] and d["then"] == "Change the cover tab to match."
    assert [o["label"] for o in d["card"]["options"]] == ["An empty shell tab", "Hide the tab"] and d["facts"] is None
    assert queue.needs_card(db) == [], "it came with its options; no card turn is spent on it"
    from fastapi.testclient import TestClient

    from api import app as api_app
    monkeypatch.setenv("MONGODB_URI", "mongomock://x")
    monkeypatch.setattr(api_app, "_db", db)
    monkeypatch.setattr(api_app, "SUPERVISOR", None)
    client = TestClient(api_app.app)
    assert client.post(f"/swarm/items/{out['questions'][0]}/answer", json={"choice": 7}).status_code == 409
    back = client.post(f"/swarm/items/{out['questions'][0]}/answer", json={"choice": 1, "text": "for now"}).json()
    assert back["status"] == "queued" and back["request"].endswith(
        "Hide the tab (The tab disappears until shells are built.). for now")


def test_a_question_asked_before_options_existed_gets_them_from_the_examiner(db):
    old = queue.question(db, "Which rows should the scorecard have, given the five proposed in roadmap.md?", "build the scorecard")
    assert [i["_id"] for i in queue.needs_card(db)] == [old["_id"]]
    queue.take(db, old["_id"], "T1")
    c = ctx("examiner", old["_id"])
    assert "options" in tools.brief(db, "examiner", old["_id"], c)["write_the_directors_card"]
    card = {"headline": "Which numbers should the swarm be measured by?", "recommended": 0, "because": "Start small.",
            "options": [{"label": "The five proposed", "means": "Catch rate, test pass rate, items per turn, undo rate, blind success."},
                        {"label": "Only the first two", "means": "Start with catch rate and test pass rate, add the rest later."}]}
    assert tools.submit(db, old["_id"], "card", card, c)["accepted"]
    now = db.work_items.find_one({"_id": old["_id"]})
    assert now["status"] == "blocked" and now["card"]["options"][1]["label"] == "Only the first two"


# -- stuck is not a decision ---------------------------------------------------------------------------------

def test_plumbing_problems_are_shown_as_stuck_with_two_plain_buttons_and_continue_really_continues(db):
    dead = queue.request(db, "the step before")
    queue.take(db, dead["_id"], "T")
    queue.release(db, dead["_id"], "out_of_budget", "gave up")
    waiting = queue.request(db, "give each gate file to its element", depends_on=[dead["_id"]])
    assert queue.tend(db) == [(waiting["_id"], "blocked")]
    o = views.overview(db)
    assert o["decisions"] == [] and o["stuck"][0]["why"] == "It was waiting for a step that was dropped."
    assert (o["stuck"][0]["go"], o["stuck"][0]["stop"]) == ("Continue without that step", "Drop this too")
    back = queue.unblock(db, waiting["_id"], "director", "continue")
    assert back["status"] == "queued" and back["dependsOn"] == []
    assert queue.tend(db) == [], "it is not blocked again the moment it is let go"
    assert queue.tend(db) == [] and queue.block(db, waiting["_id"], "director", "x")
    gone = queue.drop(db, waiting["_id"], "director", "not needed")
    assert gone["status"] == "released" and gone["release"]["reason"] == "director_dropped"


# -- the brief -----------------------------------------------------------------------------------------------

def test_the_brief_counts_what_happened_since_the_director_last_caught_up(db):
    t0 = queue.now()
    at(db, "done", plain="The bench page no longer asks you to print tray pieces.", notice="user", step=4, applyCommit="a")
    at(db, "done", plain="Each kind of check now lives in its own file.", notice="swarm", step=6, applyCommit="b")
    at(db, "done", applyCommit="c")                                         # landed before plain lines existed
    at(db, "awaiting_director", step=2)
    queue.plan_item(db)
    db.swarm_turns.insert_many([{"_id": "T1", "startedAt": queue.now(), "costEstimateUsd": 0.31},
                                {"_id": "T2", "startedAt": queue.now(), "costEstimateUsd": 1.09}])
    b = director.brief(db)
    assert b["since"] is None and b["counts"] == {"landed": 3, "undone": 0, "turns": 2, "decisions": 1, "stuck": 0, "waiting": 0}
    assert b["costEstimateUsd"] == 1.4
    assert [x["text"] for x in b["youWouldNotice"]] == ["The bench page no longer asks you to print tray pieces."]
    assert [x["isPlain"] for x in b["behindTheScenes"]] == [True, False]
    states = {st["n"]: st["state"] for s in b["roadmap"] for st in s["steps"]}
    assert states[4] == "landed" and states[6] == "landed" and states[2] == "waiting on you" and states[9] == "not started"
    director.mark_seen(db, queue.now() + timedelta(seconds=1))
    b = director.brief(db)
    assert b["counts"]["landed"] == 0 and b["counts"]["turns"] == 0 and b["counts"]["decisions"] == 1
    assert b["youWouldNotice"] == [] and states == {st["n"]: st["state"] for s in b["roadmap"] for st in s["steps"]}
    assert t0 < queue._aware(b["since"])


def test_landed_items_without_a_plain_line_get_one_in_a_catch_up_turn(db):
    a, b = at(db, "done", applyCommit="a"), at(db, "done", applyCommit="b")
    item = queue.catchup_item(db)
    assert item["kind"] == "catchup" and queue.catchup_item(db) is None, "one at a time"
    queue.take(db, item["_id"], "T1")
    c = ctx("conductor", item["_id"])
    seen = tools.brief(db, "conductor", item["_id"], c)
    assert seen["you_may_submit"] == ["plain"] and {x["id"] for x in seen["landed_without_a_plain_line"]} == {a["_id"], b["_id"]}
    assert "catch-up item" in tools.submit(db, item["_id"], "design", {}, c)["refused"]
    lines = {a["_id"]: {"plain": "The bench page has a box for your token.", "notice": "user", "roadmap_step": 2},
             b["_id"]: {"plain": "swarm/secrets.py now exists", "notice": "swarm"}}
    assert "plain words" in tools.submit(db, item["_id"], "plain", {"items": lines}, c)["refused"]
    assert db.work_items.find_one({"_id": a["_id"]})["plain"] is None, "a refused submission saves nothing"
    lines[b["_id"]]["plain"] = "Tokens now have one safe place to be kept."
    assert tools.submit(db, item["_id"], "plain", {"items": lines}, c) == {"accepted": True, "saved": 2}
    got = db.work_items.find_one({"_id": a["_id"]})
    assert (got["plain"], got["notice"], got["step"]) == ("The bench page has a box for your token.", "user", 2)
    assert queue.catchup_item(db) is None and item["_id"] not in [r["id"] for r in views.overview(db)["queue"]["closed"]]


# -- the migration -------------------------------------------------------------------------------------------

def legacy(db):
    """Work items shaped as the swarm made them before the director page: no plain, notice, step or card field."""
    made = [at(db, "done", applyCommit="abc", approach="edit the page", handoff={"result": "removed the section"},
               lastCheck={"verdict": "pass", "summary": "PASS 190 tests", "unavailable": []}),
            at(db, "awaiting_director", urgencyReasons=["api/app.py: touches how secrets are handled"]),
            at(db, "examined")]
    made.append(queue.question(db, "What should the cover tab show?", "change the cover tab"))
    made.append(queue.request(db, "pin mcp"))
    db.work_items.update_many({}, {"$unset": {"plain": "", "notice": "", "step": "", "card": ""}})
    db.epochs.insert_one({"_id": "E-1", "hypothesis": "h", "target": "t", "items": [], "undone": False})
    db.graveyard.insert_one({"_id": "G-1", "element": "viewer", "approach": "a", "whyItFailed": "w", "evidence": "e", "appliedTo": []})
    db.swarm_turns.insert_one({"_id": "T-1", "item": made[0]["_id"], "agent": "viewer", "startedAt": queue.now()})
    db.swarm_counters.insert_one({"_id": "viewer", "applied": 1, "reverted": 0})
    return made


def test_the_migration_changes_nothing_the_agents_made_and_the_page_reads_their_work(db):
    from forge import migrations
    made = legacy(db)
    names = ("work_items", "epochs", "graveyard", "swarm_turns", "swarm_counters")
    before = {n: {d["_id"]: copy.deepcopy(d) for d in db[n].find()} for n in names}
    migrations._v8_director_page(db)
    migrations._v8_director_page(db)                      # safe to run twice
    added = {"plain", "notice", "step", "card", "madeBefore"}
    for n in names:
        after = {d["_id"]: d for d in db[n].find()}
        assert set(after) == set(before[n]), f"{n}: no document added or removed"
        for _id, old in before[n].items():
            new = after[_id]
            assert {k: v for k, v in new.items() if k not in added} == old, f"{n} {_id}: an existing field changed"
            if n == "work_items":
                assert set(new) - set(old) == added and new["plain"] is None and new["madeBefore"] == "director-page"
            else:
                assert new == old
    assert migrations.SCHEMA_VERSION >= 8 and migrations._v8_director_page in [m[2] for m in migrations.MIGRATIONS]
    o = views.overview(db)                                # the new page reads the old work without a single new field
    assert len(o["decisions"]) == 2 and all(d["card"] is None and d["cardPending"] for d in o["decisions"])
    assert o["brief"]["counts"]["landed"] == 1 and o["brief"]["behindTheScenes"][0]["isPlain"] is False
    assert {i["_id"] for i in queue.needs_card(db)} == {made[1]["_id"], made[3]["_id"]}
    assert queue.catchup_item(db)["kind"] == "catchup", "the earlier landed work is said in plain words in a later turn"
    assert [i["_id"] for i in queue.next_ready(db)][:1] == [made[2]["_id"]], "work in flight carries on where it was"


def test_the_migration_is_safe_on_a_database_with_no_swarm_yet(db):
    from forge import migrations
    migrations._v8_director_page(db)
    assert "work_items" not in db.list_collection_names()


# -- a token never belongs in the queue ----------------------------------------------------------------------

FAKE = "hf_" + "Zz9" * 11            # shaped like a token; not one


def test_a_request_that_holds_a_token_is_refused_and_one_already_there_is_scrubbed(db):
    with pytest.raises(queue.QueueError, match="bench page"):
        queue.request(db, f"here is the huggingFace token: {FAKE}")
    assert db.work_items.count_documents({}) == 0
    only = queue.request(db, "placeholder")
    real = queue.request(db, "placeholder two")
    db.work_items.update_one({"_id": only["_id"]}, {"$set": {"title": f"here is the huggingFace token: {FAKE}",
                                                            "request": f"here is the huggingFace token: {FAKE}"}})
    db.work_items.update_one({"_id": real["_id"]}, {"$set": {"request": f"Run the Space test with {FAKE} and keep the contact sheet"}})
    assert sorted(i for i, what in queue.tend(db) if what == "scrubbed") == sorted([only["_id"], real["_id"]])
    assert FAKE not in str(list(db.work_items.find()))
    a, b = db.work_items.find_one({"_id": only["_id"]}), db.work_items.find_one({"_id": real["_id"]})
    assert a["status"] == "released" and a["release"]["reason"] == "director_dropped", "nothing to build: closed"
    assert b["status"] == "queued" and queue.REMOVED in b["request"] and "contact sheet" in b["request"]
    assert queue.tend(db) == [] and [i["_id"] for i in queue.next_ready(db)] == [real["_id"]]


def test_roadmap_chips_are_short_and_plain():
    titles = [st["title"] for s in director.roadmap() for st in s["steps"]]
    assert len(titles) >= 11 and all(len(t) <= 44 and "`" not in t and "/" not in t for t in titles), titles


def test_the_brief_says_where_the_product_is(db, tmp_path):
    road = tmp_path / "roadmap.md"
    road.write_text("## 1. Epoch 1: the first concept image\n\nThe goal: a person sees concept images and picks one.\n\n"
                    "12. **Ask the questions.** [done]\n19. **The Concept tab.** The page.\n")
    parsed = director.roadmap(road)
    assert parsed[0]["goal"] == "a person sees concept images and picks one."
    assert [(s["n"], s["done"]) for s in parsed[0]["steps"]] == [(12, True), (19, False)]
    b = director.brief(db)
    assert "canNow" in b and set(b["landedEver"]) == {"user", "all"} and all("goal" in s for s in b["roadmap"])


def test_a_stuck_item_that_keeps_coming_back_says_which_dropped_step_it_needs(db):
    from swarm import views
    dep = queue.request(db, "loosen the kept test")
    it = queue.request(db, "change the Nano entry", depends_on=[dep["_id"]])
    db.work_items.update_one({"_id": dep["_id"]}, {"$set": {"status": "released", "plain": "The kept check accepts the new wording."}})
    db.work_items.update_one({"_id": it["_id"]}, {"$set": {"status": "blocked", "blockedOn": "dependency", "blockedFrom": "queued"}})
    assert views.needs_dropped_step(db, db.work_items.find_one({"_id": it["_id"]})) is None, "the first time, continuing is a fair offer"
    db.work_items.update_one({"_id": it["_id"]}, {"$push": {"decisions": {"$each": [
        {"who": "director", "what": "unblocked: continue", "at": queue.now()},
        {"who": "agent", "what": f"waits for {dep['_id']}: the kept test still pins it", "at": queue.now()}]}}})
    card = views._stuck(db, db.work_items.find_one({"_id": it["_id"]}))
    assert card["needs"] == dep["_id"] and card["go"] == "Bring that step back" and "The kept check accepts" in card["why"]
