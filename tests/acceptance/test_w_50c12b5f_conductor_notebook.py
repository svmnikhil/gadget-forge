"""W-50c12b5f: the Conductor keeps a notebook like the other agents, and its brief says so."""
import re
from pathlib import Path

import mongomock
import pytest

from swarm import queue, supervisor, tools

REPO = Path(__file__).resolve().parents[2]
BRIEF = REPO / "swarm" / "agents" / "conductor" / "brief.md"
ACC = "def test_it():\n    assert True\n"


def _notebook_paragraphs():
    """The paragraphs of the Conductor's brief that speak of the notebook, lower-cased and joined."""
    paras = re.split(r"\n\s*\n", BRIEF.read_text())
    return "\n".join(p for p in paras if "notebook" in p.lower()).lower()


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "NOTEBOOKS", tmp_path / "notebooks")
    return mongomock.MongoClient().forge


def _turn(db, item_id, turn):
    queue.take(db, item_id, turn)
    return {"agent": "conductor", "item": item_id, "turn": turn, "repo": REPO, "capabilities": ("unit",),
            "worktree": str(REPO)}


# -- the brief ----------------------------------------------------------------------------------------------

def test_the_brief_says_a_submit_may_carry_the_notebook_whole_and_capped():
    said = _notebook_paragraphs()
    assert said, "the Conductor's brief never mentions the notebook"
    assert "`notebook`" in said, "the brief must name the `notebook` field a submit carries"
    assert str(tools.NOTEBOOK_MAX_LINES) in said and "200" in said, "the brief must give the cap of 200 lines"
    assert "whole" in said or "rewrit" in said, "the brief must say the notebook is rewritten whole"
    names_each = all(k in said for k in ("design", "release", "plan"))
    assert names_each or "any submit" in said or "every submit" in said, \
        "the brief must say which submits may carry it: design, release and plan"


def test_the_brief_says_to_record_where_things_are_in_the_repo():
    said = _notebook_paragraphs()
    assert "where" in said and "repo" in said, "the brief must say to record where things are in the repo"


def test_the_rest_of_the_brief_is_kept():
    text = BRIEF.read_text()
    assert text.startswith("# Conductor")
    for kept in ("swarm_brief", "needs_split", "missing_dependency", "waits_for", "tests/acceptance/", "`plain`",
                 "`notice`", "roadmap_step", "swarm/plan/roadmap.md", "{question, then, options, recommended, because}",
                 "planning turn", "catch-up turn", "You cannot edit files or run commands"):
        assert kept in text, f"the brief lost: {kept}"


# -- the notebook itself ------------------------------------------------------------------------------------

def test_a_design_a_release_and_a_plan_each_rewrite_the_conductors_notebook(db):
    a = queue.request(db, "say hello in the readme")["_id"]
    out = tools.submit(db, a, "design", {
        "title": "hello", "element": "platform", "complexity": "routine", "files": ["README.md"],
        "plain": "The front page of the project now greets the reader.", "notice": "swarm",
        "acceptance": {"test": "tests/acceptance/test_hello.py", "environment": "unit", "source": ACC},
        "notebook": "from a design\nthe queue lives in swarm/queue.py"}, _turn(db, a, "T1"))
    assert out.get("accepted"), out
    assert tools.notebook_path("conductor").read_text() == "from a design\nthe queue lives in swarm/queue.py\n"

    b = queue.request(db, "something too big")["_id"]
    out = tools.submit(db, b, "release", {"reason": "out_of_budget", "note": "stopping",
                                          "notebook": "from a release"}, _turn(db, b, "T2"))
    assert out.get("accepted"), out
    assert tools.notebook_path("conductor").read_text() == "from a release\n", "rewritten whole, never appended to"

    c = queue.plan_item(db)["_id"]
    out = tools.submit(db, c, "plan", {"note": "nothing can move without the director", "requests": [],
                                       "questions": [], "notebook": "from a plan"}, _turn(db, c, "T3"))
    assert out.get("accepted"), out
    assert tools.notebook_path("conductor").read_text() == "from a plan\n"


def test_a_notebook_over_the_cap_is_refused_and_the_old_one_stays(db):
    tools.write_notebook("conductor", "the one that was there")
    i = queue.request(db, "anything")["_id"]
    long = "\n".join(f"line {n}" for n in range(tools.NOTEBOOK_MAX_LINES + 1))
    out = tools.submit(db, i, "release", {"reason": "out_of_budget", "note": "stopping", "notebook": long},
                       _turn(db, i, "T1"))
    assert "cap is 200" in out["refused"]
    assert db.work_items.find_one({"_id": i})["status"] == "queued"
    assert tools.notebook_path("conductor").read_text() == "the one that was there\n"


def test_the_brief_tells_the_conductor_its_cap(db):
    i = queue.request(db, "anything")["_id"]
    assert tools.brief(db, "conductor", i, _turn(db, i, "T1"))["caps"]["notebook_lines"] == 200


def test_the_notebook_is_shown_to_the_conductor_at_the_start_of_each_turn(db, tmp_path):
    brief = BRIEF.read_text().strip()
    before = supervisor.command("conductor", "p", tmp_path / "mcp.json", "claude-fable-5-2", claude="claude")
    assert before[before.index("--append-system-prompt") + 1] == brief, "with no notebook the session gets the brief alone"
    tools.write_notebook("conductor", "the supervisor builds the command in swarm/supervisor.py")
    cmd = supervisor.command("conductor", "p", tmp_path / "mcp.json", "claude-fable-5-2", claude="claude")
    given = cmd[cmd.index("--append-system-prompt") + 1]
    assert given.startswith(brief)
    assert given.endswith("# Your notebook from earlier turns\n\nthe supervisor builds the command in swarm/supervisor.py")
    assert "notebook" in brief.lower(), "the brief it is shown must tell it the notebook is its own to keep"
