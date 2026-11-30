"""The user's design choices: offered by the crew, checked by code, picked by the user, binding on every gate after."""
import copy
import os

import mongomock
import pytest

from conftest import CHOICES
from forge import choices, gitops, runner, session
from swarm import forge_run

pytestmark = pytest.mark.choices
GIT_ID = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("IDEAS_REPO", str(tmp_path / "ideas-repo"))
    for k, v in GIT_ID.items():
        monkeypatch.setenv(k, v)
    return mongomock.MongoClient().forge


def test_a_new_idea_starts_with_choices_and_waits_for_the_user(db):
    job = session.start(db, "A desk light with a button", "nikhil")
    jid = job["jobId"]
    assert job["gates"][0] == "design_choices"
    b = session.brief(db, jid)
    assert b["gate"] == "design_choices" and b["crew"] == ["Steve", "Tesla", "Archie", "Linus"] and "# Archie" in b["role_instructions"]
    assert b["the_users_bench"]["breadboard"]["partId"] == "bb-830" and b["the_users_bench"]["other_breadboards"]
    r = session.submit(db, jid, "design_choices", CHOICES)
    assert r["passed"] and r["state"] == "awaiting_choices" and "cannot choose for them" in r["next"]
    assert session.status(db, jid)["status"] == "awaiting_choices"
    early = session.submit(db, jid, "goal_spec", {"intent": "x"})                        # nothing is designed before the user picks
    assert not early["accepted"] and "has not chosen yet" in early["reason"]
    assert session.brief(db, jid)["state"] == "awaiting_choices"

    bad = session.choose(db, jid, {"place": "desk"})
    assert not bad["chosen"] and "'power' needs one of: usb, cells" in bad["reason"]
    done = session.choose(db, jid, {"place": "shelf", "power": "cells"})
    assert done["chosen"] and [c["name"] for c in done["choices"]] == ["On a shelf", "AA batteries", "Solid walls"]   # walls: offered by code, plain when not picked
    assert not session.choose(db, jid, {"place": "desk", "power": "usb"})["chosen"]      # picked once
    wake = db.messages.find_one({"status": "queued", "source": "system"})
    assert "How is it powered? -> AA batteries" in wake["text"]

    b = session.brief(db, jid)
    assert b["gate"] == "goal_spec" and b["the_user_chose"]["choices"][1]["sets"] == {"power": "battery"}
    assert "never swap it" in b["the_user_chose"]["rule"]
    ddir = gitops.design_dir("nikhil", job["slug"])
    assert choices.setting(ddir, "power") == "battery" and choices.setting(ddir, "seen_from") == "front"


def test_the_offer_is_held_to_its_shape(db):
    jid = session.start(db, "A desk light with a button", "nikhil")["jobId"]

    def offer(change):
        data = copy.deepcopy(CHOICES)
        change(data)
        return session.submit(db, jid, "design_choices", data)

    r = offer(lambda d: d["decisions"].pop(1))
    assert not r["passed"]                                                               # two decisions at least
    r = offer(lambda d: d["decisions"][1].update(id="supply"))
    assert not r["passed"] and "'power' decision is missing" in r["output"]
    r = offer(lambda d: d["decisions"][1]["options"][1].update(recommended=True))
    assert not r["passed"] and "exactly one option is recommended" in r["output"]
    r = offer(lambda d: d["decisions"][0]["options"][0].update(name="On a desk right in front of you"))
    assert not r["passed"] and "name is over 4 words" in r["output"]


def test_a_chosen_breadboard_replaces_the_bench_one(db):
    job = session.start(db, "A desk light with a button", "nikhil")
    data = copy.deepcopy(CHOICES)
    data["decisions"].append({"id": "size", "owner": "Archie", "question": "How compact should it be?", "options": [
        {"id": "full", "name": "Your breadboard", "line": "Uses the board you have.", "extra_cost_cad": 0, "recommended": True},
        {"id": "half", "name": "Half-size board", "line": "Half as long; needs a new breadboard.", "extra_cost_cad": 5, "size": "smaller",
         "sets": {"breadboardId": "bb-400"}}]})
    assert session.submit(db, job["jobId"], "design_choices", data)["passed"]
    ddir = gitops.design_dir("nikhil", job["slug"])
    assert session._bench_ids(db, "nikhil", ddir)[1] == "bb-830"
    session.choose(db, job["jobId"], {"place": "desk", "power": "usb", "size": "half"})
    assert session._bench_ids(db, "nikhil", ddir)[1] == "bb-400"
    data["decisions"][2]["options"][1]["sets"]["breadboardId"] = "bb-9000"
    assert "is not a breadboard" in "; ".join(choices.problems(data, {"bb-830", "bb-400"}))


def test_the_crew_cannot_choose_and_a_change_does_not_ask_again(db, tmp_path):
    cmd = runner.command("hi", tmp_path / "m.json", claude="claude")
    assert "mcp__gadgetforge__forge_choose" in cmd[cmd.index("--disallowedTools") + 1]
    assert "forge_choose" not in cmd[cmd.index("--allowedTools") + 1]
    from forge import ledger
    db.ideas.insert_one({"userId": "nikhil", "slug": "lamp"})
    jid = ledger.create_job(db, "lamp", "make it brighter", "nikhil")
    assert "design_choices" not in [g["gateId"] for g in db.jobs.find_one({"_id": jid})["gates"]]


def test_the_test_user_picks_and_a_bad_answer_falls_back_to_the_recommended():
    off = {"decisions": CHOICES["decisions"], "recommended": choices.recommended(CHOICES)}
    prompt = forge_run.choices_prompt("You are a hobbyist.", "A light.", off)
    unknown = {**off, "decisions": [{**off["decisions"][1], "options": [{**o, "extra_cost_cad": None} for o in off["decisions"][1]["options"]]}]}
    assert "cost unknown" in forge_run.choices_prompt("p", "i", unknown)
    assert "power: How is it powered?" in prompt and "- cells: AA batteries." in prompt and "+$4.50" in prompt
    assert forge_run._parse_picks('Sure: {"place": "shelf", "power": "cells"}', off) == ({"place": "shelf", "power": "cells"}, [])
    assert forge_run._parse_picks('{"place": "moon"}', off) == ({"place": "desk", "power": "usb"}, ["place", "power"])
    assert forge_run._parse_picks('I like {"place": "shelf"} and {"power": "cells"}', off)[0] == {"place": "shelf", "power": "cells"}
    assert forge_run.fixed_picks({"picks": {"power": "battery"}}, off) == {"power": "cells"}
    assert forge_run.fixed_picks({"picks": {"seen_from": "front"}}, off) == {"place": "shelf"}


def test_unattended_crew_cannot_cancel_and_null_sets_do_not_block_fixed_picks(tmp_path):
    cmd = runner.command("hi", tmp_path / "m.json", claude="claude", unattended=True)
    assert "mcp__gadgetforge__forge_cancel" in cmd[cmd.index("--disallowedTools") + 1]
    assert "forge_cancel" not in cmd[cmd.index("--allowedTools") + 1]
    assert "never cancel the job" in cmd[cmd.index("--append-system-prompt") + 1].lower()
    off = copy.deepcopy(CHOICES)
    for d in off["decisions"]:
        for o in d["options"]:
            o["sets"] = {"power": None, "place": None, "seen_from": None, "breadboardId": None, **o["sets"]}
    assert forge_run.fixed_picks({"picks": {"power": "usb", "seen_from": "front"}}, off) == {"place": "shelf", "power": "usb"}


@pytest.mark.choices
def test_every_user_is_offered_the_shells_wall_type_by_code(db_env=None):
    from forge import choices
    data = choices.with_standard(copy.deepcopy(CHOICES))
    wall = data["decisions"][-1]
    assert wall["id"] == "wall" and wall["owner"] == "Archie" and [o["id"] for o in wall["options"]] == ["solid", "grid", "frame"]
    assert [o["sets"]["wall"] for o in wall["options"]] == list(choices.WALLS)
    assert choices.problems(data, {"bb-400", "bb-830"}) == []
    assert choices.with_standard(data) == data                                     # offered once
