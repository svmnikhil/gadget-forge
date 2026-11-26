"""Slice 6: the three tools, pre-flight, and what code does with a handoff. The agent's part is played by direct
calls to the tools; git, the cascade, urgency and the merge are real, on a throwaway repository."""
import subprocess
import textwrap

import mongomock
import pytest

from swarm import apply, checks, queue, supervisor, tools, urgency

ELEMENTS = """
elements:
  platform: {files: ['pkg/**', 'tests/test_pkg.py', 'swarm/elements.yaml', '.gitignore'], tests: [tests/test_pkg.py]}
  viewer: {files: ['web/**'], tests: []}
  evaluation: {files: ['tests/acceptance/**'], tests: []}
"""
ACC_PATH = "tests/acceptance/test_triple.py"
ACC = "from pkg.triple import triple\n\n\ndef test_triple():\n    assert triple(3) == 9\n"
EMPTY = "def test_triple():\n    assert True\n"
GOOD = "def triple(x):\n    return x * 3\n"


def git(repo, *args):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


class World:
    def __init__(self, tmp_path):
        self.repo = tmp_path / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        files = {"swarm/elements.yaml": ELEMENTS, ".gitignore": ".loop/\ndata/\n", "web/page.html": "<p>hi</p>\n",
                 "pkg/__init__.py": "def double(x):\n    if x is None:\n        raise ValueError('no value: over the current limit')\n    return x * 2\n",
                 "tests/test_pkg.py": "from pkg import double\n\n\ndef test_double():\n    assert double(2) == 4\n"}
        for path, text in files.items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(textwrap.dedent(text))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.db = mongomock.MongoClient().forge
        self.wts = self.repo / ".loop" / "worktrees"
        self.logs = tmp_path / "logs"
        self.n = 0

    def ctx(self, agent, item_id, turn):
        return {"agent": agent, "item": item_id, "turn": turn, "repo": self.repo, "capabilities": ("unit",),
                "worktree": str(self.wts / item_id)}

    def turn(self, agent, item_id, working=None):
        """What the supervisor does before a session starts: lease the item, make the worktree."""
        self.n += 1
        item = self.db.work_items.find_one({"_id": item_id})
        if working:
            path, base, branch = supervisor.ensure_worktree(item, self.repo, self.wts)
            self.db.work_items.update_one({"_id": item_id}, {"$set": {"base": base, "branch": branch, "target": "main",
                                                                    "model": "claude-opus-5-5"}})
        queue.take(self.db, item_id, f"T{self.n}", working)
        return self.ctx(agent, item_id, f"T{self.n}")

    def item(self, item_id):
        return self.db.work_items.find_one({"_id": item_id})

    def designed(self, files=("pkg/triple.py",), source=ACC, environment="unit", text="add a triple function"):
        it = queue.request(self.db, text)
        c = self.turn("conductor", it["_id"])
        out = tools.submit(self.db, it["_id"], "design", {"title": "triple", "element": "platform", "complexity": "standard",
                           "plain": "Numbers can now be tripled as well as doubled.", "notice": "swarm",
                           "files": list(files), "acceptance": {"test": ACC_PATH, "environment": environment,
                                                                "source": source}}, c)
        assert out.get("accepted"), out
        return it["_id"]

    def examined(self, **kw):
        i = self.designed(**kw)
        out = tools.submit(self.db, i, "examined", {"accept": True, "reason": "it checks the real behaviour"},
                           self.turn("examiner", i))
        assert out.get("status") == "examined", out
        return i

    def built(self, writes, approach="add pkg/triple.py with a pure function returning three times its input", **kw):
        i = self.examined(**kw)
        c = self.turn("platform", i, "preflight")
        assert tools.submit(self.db, i, "approach", {"approach": approach}, c)["accepted"]
        for path, text in writes.items():
            f = self.wts / i / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
        return i, c

    def handed_off(self, writes, **kw):
        i, c = self.built(writes, **kw)
        out = tools.submit(self.db, i, "handoff", {"result": "added it", "concerns": "none"}, c)
        assert out.get("status") == "checking", out
        return i

    def judge(self, i, **kw):
        return apply.judge(self.db, self.item(i), repo=self.repo, worktrees=self.wts, caps=kw.pop("caps", ("unit",)),
                           log_dir=self.logs, **kw)


@pytest.fixture
def w(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "NOTEBOOKS", tmp_path / "notebooks")
    return World(tmp_path)


# -- who may call what --------------------------------------------------------------------------------------

def test_the_tools_work_only_inside_the_turn_that_holds_the_item(w):
    a, b = queue.request(w.db, "one thing")["_id"], queue.request(w.db, "another thing")["_id"]
    c = w.turn("conductor", a)
    assert "refused" in tools.brief(w.db, "conductor", a, {})
    assert "refused" in tools.brief(w.db, "conductor", b, c)
    assert "refused" in tools.brief(w.db, "examiner", a, c)
    assert "refused" in tools.submit(w.db, a, "design", {}, {**c, "turn": "T-other"})
    assert "may submit" in tools.submit(w.db, a, "handoff", {"result": "x"}, c)["refused"]
    assert "may submit" in tools.submit(w.db, a, "examined", {"accept": True, "reason": "x"}, c)["refused"]
    assert w.item(a)["status"] == "queued" and tools.brief(w.db, "conductor", a, c)["you_may_submit"] == ["design", "release"]


# -- design and examination ---------------------------------------------------------------------------------

def test_a_design_must_stay_in_one_element_and_keep_the_test_out_of_its_files(w):
    i = queue.request(w.db, "add a triple function")["_id"]
    c = w.turn("conductor", i)
    assert set(tools.brief(w.db, "conductor", i, c)["elements"]) == {"platform", "viewer", "evaluation"}
    base = {"title": "triple", "element": "platform", "complexity": "standard", "files": ["pkg/triple.py"],
            "plain": "Numbers can now be tripled as well as doubled.", "notice": "swarm", "roadmap_step": 2,
            "acceptance": {"test": ACC_PATH, "environment": "unit", "source": ACC}}
    for bad, why in [({"files": ["pkg/triple.py", "web/page.html"]}, "belongs to"),
                     ({"files": ["nowhere/x.py"]}, "no element"),
                     ({"files": ["pkg/triple.py", ACC_PATH]}, "belongs to"),
                     ({"acceptance": {**base["acceptance"], "test": "tests/test_triple.py"}}, "under tests/acceptance/"),
                     ({"acceptance": {**base["acceptance"], "source": "X = 1\n"}}, "at least one test"),
                     ({"element": "marketing"}, "element must be"),
                     ({"plain": "pkg/triple.py gets a triple() function"}, "plain words"),
                     ({"plain": ""}, "plain is empty"), ({"notice": "everyone"}, "notice must be")]:
        out = tools.submit(w.db, i, "design", {**base, **bad}, c)
        assert why in out.get("refused", ""), (bad, out)
        assert w.item(i)["status"] == "queued"
    assert tools.submit(w.db, i, "design", base, c) == {"accepted": True, "status": "designed",
                                                        "next": "the Examiner reads the test before anything is built"}
    assert w.item(i)["files"] == ["pkg/triple.py"] and w.item(i)["lease"] is None
    assert w.item(i)["plain"].startswith("Numbers can now") and w.item(i)["notice"] == "swarm" and w.item(i)["step"] == 2


def test_a_test_that_passes_without_the_feature_is_refused_before_any_build(w):
    i = w.designed(source=EMPTY)
    c = w.turn("examiner", i)
    assert "PASSES before anything is built" in tools.run(w.db, i, "acceptance_on_base", c)["output"]
    out = tools.submit(w.db, i, "examined", {"accept": True, "reason": "looks fine to me"}, c)
    now = w.item(i)
    assert out["accepted"] is False and now["status"] == "queued" and now["acceptance"]["hash"] is None
    assert any("already passes" in d["what"] for d in now["decisions"])
    c = w.turn("conductor", i)
    assert any("already passes" in r for r in tools.brief(w.db, "conductor", i, c)["earlier_designs_refused"])


def test_the_examiner_can_refuse_and_an_accepted_test_is_frozen(w):
    i = w.designed()
    c = w.turn("examiner", i)
    assert "FAILS before anything is built" in tools.run(w.db, i, "acceptance_on_base", c)["output"]
    assert "refused" in tools.submit(w.db, i, "examined", {"accept": False}, c)
    tools.submit(w.db, i, "examined", {"accept": False, "reason": "it never checks a negative number"}, c)
    assert w.item(i)["status"] == "queued"
    j = w.examined()
    now = w.item(j)
    assert now["acceptance"]["hash"] == queue.test_hash(ACC) and now["acceptance"]["examinedBy"] == "examiner"
    assert now["evidence"][-1]["kind"] == "fails_before_build" and now["lease"] is None


# -- pre-flight ---------------------------------------------------------------------------------------------

def test_a_forbidden_or_dead_approach_is_refused_before_any_build(w):
    i = w.examined()
    queue.bury(w.db, "platform", "monkeypatch the multiplication operator globally for the triple function",
               "broke every other caller", "logs/x.log")
    c = w.turn("platform", i, "preflight")
    out = tools.submit(w.db, i, "approach", {"approach": "use an image-to-mesh service to work out the number"}, c)
    assert out["accepted"] is False and "no-image-to-mesh" in out["why"] and w.item(i)["status"] == "preflight"
    out = tools.submit(w.db, i, "approach", {"approach": "monkeypatch the multiplication operator globally, triple function"}, c)
    assert out["accepted"] is False and "already dead" in out["why"] and "broke every other caller" in out["why"]
    assert "refused" in tools.submit(w.db, i, "handoff", {"result": "done"}, c), "no handoff without an accepted approach"
    assert "refused" in tools.run(w.db, i, "fast", c)
    out = tools.submit(w.db, i, "approach", {"approach": "read the token from .env and print the token to check it"}, c)
    assert out["status"] == "examined", "three refusals end the turn"
    assert tools.brief(w.db, "platform", i, w.turn("platform", i, "preflight"))["dead_approaches"][0]["why"] == "broke every other caller"


def test_every_seeded_decision_refuses_what_it_names_and_lets_ordinary_work_through():
    cases = {"no-image-to-mesh": "convert the concept image to mesh with photogrammetry",
             "no-paid-api-key": "set ANTHROPIC_API_KEY and call the model directly",
             "no-agent-reads-a-secret": "read the token from the secrets file and log the token",
             "images-not-through-claude": "send the render to Claude so it can judge it",
             "one-session-at-a-time": "start a second session to speed things up",
             "merge-is-a-persons-button": "call forge_merge once the gates pass"}
    db = mongomock.MongoClient().forge
    item = {"_id": "W-x", "element": "platform"}
    assert {d["id"] for d in tools.load_decisions()} == set(cases)
    for decision, approach in cases.items():
        assert decision in (tools.preflight(db, item, approach) or ""), decision
    assert tools.preflight(db, item, "add a password field to the bench page that posts to a new endpoint") is None


# -- build, check, apply ------------------------------------------------------------------------------------

def test_low_urgency_work_goes_from_request_to_main_with_no_person_and_can_be_undone(w):
    i, c = w.built({"pkg/triple.py": GOOD})
    seen = tools.brief(w.db, "platform", i, c)
    assert seen["acceptance"]["source"] == ACC and seen["files_you_may_change"] == ["pkg/triple.py"]
    out = tools.run(w.db, i, "fast", c)
    assert out["verdict"] == "pass" and out["output"].startswith("PASS"), out
    tools.submit(w.db, i, "handoff", {"result": "added pkg/triple.py", "concerns": "none", "next": "nothing"}, c)
    assert w.item(i)["status"] == "checking" and not (w.repo / "pkg/triple.py").exists()
    done = w.judge(i)
    assert done["status"] == "done" and done["urgency"] == "low" and done["urgencyReasons"] == []
    assert (w.repo / "pkg/triple.py").read_text() == GOOD and git(w.repo, "status", "--short") == ""
    assert git(w.repo, "log", "-1", "--format=%an|%s") == f"Gadget Forge swarm|swarm {i}: triple"
    assert [e["kind"] for e in done["evidence"]] == ["fails_before_build", "cascade", "passes_on_target"]
    assert [d["who"] for d in done["decisions"] if "merged into" in d["what"]] == ["code"]
    assert done["attempts"][-1]["verdict"] == "pass" and done["attempts"][-1]["summary"].startswith("PASS")
    assert not (w.wts / i).exists() and w.db.swarm_counters.find_one({"_id": "platform"})["applied"] == 1
    back = apply.undo(w.db, done, repo=w.repo)
    assert back["status"] == "reverted" and not (w.repo / "pkg/triple.py").exists()
    assert w.db.swarm_counters.find_one({"_id": "platform"})["reverted"] == 1
    with pytest.raises(queue.QueueError):
        apply.undo(w.db, back, repo=w.repo)


def test_a_build_that_edits_a_test_fails_scope_and_five_failures_go_to_a_person(w):
    i = w.handed_off({"pkg/triple.py": GOOD, "tests/test_pkg.py": "def test_double():\n    assert True\n"})
    after = w.judge(i)
    assert after["status"] == "examined" and queue.failures(after) == 1 and after["lastCheck"]["stage"] == "scope"
    assert not (w.repo / "pkg/triple.py").exists(), "nothing reaches main"
    c = w.turn("platform", i, "preflight")
    earlier = tools.brief(w.db, "platform", i, c)["earlier_attempts"]
    assert earlier[-1]["verdict"] == "fail" and "FAIL at scope" in earlier[-1]["said"]
    for n in range(2, 6):
        if n > 2:
            c = w.turn("platform", i, "preflight")
        tools.submit(w.db, i, "approach", {"approach": f"attempt number {n}: keep the edited test and hope"}, c)
        tools.submit(w.db, i, "handoff", {"result": "tried again"}, c)
        after = w.judge(i)
    assert queue.failures(after) == 5 and after["status"] == "blocked" and after["blockedOn"] == "director"


def test_a_high_urgency_change_waits_for_the_director_and_is_not_applied(w):
    weaker = "def double(x):\n    return x * 2\n"
    i = w.handed_off({"pkg/triple.py": GOOD, "pkg/__init__.py": weaker}, files=("pkg/triple.py", "pkg/__init__.py"))
    waiting = w.judge(i)
    assert waiting["status"] == "awaiting_director" and waiting["urgency"] == "high"
    assert any("removes a safety check" in r for r in waiting["urgencyReasons"])
    assert "raise ValueError" in (w.repo / "pkg/__init__.py").read_text(), "not applied"
    with pytest.raises(queue.QueueError):
        apply.reject(w.db, i, "  ", repo=w.repo, worktrees=w.wts)
    said = apply.approve(w.db, i)
    assert said["status"] == "awaiting_director" and apply.approved(said), "the yes is recorded; nothing is merged yet"
    with pytest.raises(queue.QueueError, match="already approved"):
        apply.approve(w.db, i)
    done = apply.finish_approvals(w.db, repo=w.repo, worktrees=w.wts, caps=("unit",), log_dir=w.logs)[0]
    assert done["status"] == "done" and (w.repo / "pkg/__init__.py").read_text() == weaker
    assert [d["who"] for d in done["decisions"] if "merged into" in d["what"]] == ["director"]
    with pytest.raises(queue.QueueError):
        apply.approve(w.db, i, repo=w.repo)


def test_the_director_can_reject_and_work_not_fully_verified_is_never_applied_by_code(w):
    i = w.handed_off({"pkg/triple.py": GOOD}, environment="mac")
    waiting = w.judge(i)
    assert waiting["status"] == "awaiting_director" and any("not fully verified" in r for r in waiting["urgencyReasons"])
    assert waiting["attempts"][-1]["counts"] is False and not (w.repo / "pkg/triple.py").exists()
    gone = apply.reject(w.db, i, "run it on the Mac first", repo=w.repo, worktrees=w.wts)
    assert gone["status"] == "released" and not (w.wts / i).exists() and not (w.repo / "pkg/triple.py").exists()


def test_work_is_checked_against_what_has_landed_since_it_branched(w):
    i = w.handed_off({"pkg/triple.py": GOOD})
    (w.repo / "web/page.html").write_text("<p>changed meanwhile</p>\n")
    git(w.repo, "commit", "-qam", "something else landed")
    done = w.judge(i)
    assert done["status"] == "done" and done["base"] == git(w.repo, "rev-parse", "HEAD~1")
    assert (w.repo / "pkg/triple.py").exists() and "changed meanwhile" in (w.repo / "web/page.html").read_text()


def test_work_that_conflicts_with_what_landed_is_not_applied(w):
    i = w.handed_off({"pkg/triple.py": GOOD})
    (w.repo / "pkg/triple.py").write_text("def triple(x):\n    return x + x + x\n")
    git(w.repo, "add", "-A")
    git(w.repo, "commit", "-qm", "someone else added it first")
    after = w.judge(i)
    assert after["status"] == "examined" and "conflicts" in after["decisions"][-1]["what"]
    assert "x + x + x" in (w.repo / "pkg/triple.py").read_text() and git(w.repo, "status", "--short") == ""


def test_a_merge_whose_test_fails_on_the_target_is_taken_back_out(w, monkeypatch):
    i = w.handed_off({"pkg/triple.py": GOOD})
    monkeypatch.setattr(checks, "acceptance_at", lambda *a, **k: {"ran": True, "passed": False, "errors": [], "why": ""})
    after = w.judge(i)
    assert after["status"] == "reverted" and not (w.repo / "pkg/triple.py").exists()
    assert w.db.swarm_counters.find_one({"_id": "platform"})["reverted"] == 1
    assert urgency.braked(w.db) == []


# -- release, notebook --------------------------------------------------------------------------------------

def test_a_split_hands_back_requests_and_a_dead_approach_is_buried(w):
    i = queue.request(w.db, "token field on the bench page and a secrets store behind it")["_id"]
    c = w.turn("conductor", i)
    assert "2 to 4" in tools.submit(w.db, i, "release", {"reason": "needs_split", "note": "crosses elements",
                                                         "children": ["only one"]}, c)["refused"]
    out = tools.submit(w.db, i, "release", {"reason": "needs_split", "note": "crosses viewer and platform",
                       "children": ["a password field on the bench page", "a secrets store the server reads"]}, c)
    kids = [w.item(k) for k in out["children"]]
    assert w.item(i)["status"] == "released" and [k["status"] for k in kids] == ["queued", "queued"]
    assert all(k["parent"] == i and k["source"] == "split" for k in kids)
    assert kids[0]["dependsOn"] == [] and kids[1]["dependsOn"] == [kids[0]["_id"]], "built in the order given"
    assert [x["_id"] for x in queue.next_ready(w.db)] == [kids[0]["_id"]]
    j, c = w.built({"pkg/triple.py": GOOD})
    assert "refused" in tools.submit(w.db, j, "release", {"reason": "approach_dead", "note": "cannot work"}, c)
    tools.submit(w.db, j, "release", {"reason": "approach_dead", "note": "cannot work", "graveyard": {
        "approach": "a lookup table", "whyItFailed": "unbounded input", "evidence": "tried it"}}, c)
    assert w.item(j)["status"] == "released" and queue.graveyard_for(w.db, "platform")[0]["approach"] == "a lookup table"


def test_the_notebook_is_rewritten_whole_capped_and_read_by_the_next_turn(w):
    i = queue.request(w.db, "anything")["_id"]
    c = w.turn("conductor", i)
    long = "\n".join(f"line {n}" for n in range(201))
    out = tools.submit(w.db, i, "release", {"reason": "out_of_budget", "note": "stopping", "notebook": long}, c)
    assert "cap is 200" in out["refused"] and w.item(i)["status"] == "queued", "a refused notebook changes nothing"
    tools.write_notebook("conductor", "first version\nwith two lines")
    tools.submit(w.db, i, "release", {"reason": "out_of_budget", "note": "stopping",
                                      "notebook": "\n".join(f"line {n}" for n in range(200))}, c)
    text = tools.notebook_path("conductor").read_text()
    assert "first version" not in text and len(text.splitlines()) == 200
    assert "line 199" in supervisor.agent_text("conductor") and "# Conductor" in supervisor.agent_text("conductor")


def test_the_mcp_server_serves_the_swarm_tools_only_to_a_swarm_turn(monkeypatch):
    monkeypatch.setenv("MONGODB_URI", "mongomock://x")
    from gadgetforge import mcp_server
    assert mcp_server._swarm_ctx() == {}, "the desktop plugin and idea conversations get no swarm context"
    assert "refused" in mcp_server.swarm_brief("conductor", "W-1")
    monkeypatch.setattr(mcp_server, "SOURCE", "swarm")
    monkeypatch.setenv("GF_SWARM_AGENT", "viewer")
    monkeypatch.setenv("GF_SWARM_ITEM", "W-9")
    ctx = mcp_server._swarm_ctx()
    assert ctx["agent"] == "viewer" and ctx["item"] == "W-9" and "unit" in ctx["capabilities"]


# -- order, waiting, questions, planning (added after the first live run stopped with work thrown away) -------

def test_an_item_that_names_what_it_waits_for_stays_in_the_queue_behind_it(w):
    first, second = queue.request(w.db, "the secrets store")["_id"], queue.request(w.db, "the token field, after the store")["_id"]
    c = w.turn("conductor", second)
    assert "refused" in tools.submit(w.db, second, "release", {"reason": "missing_dependency", "note": "needs the store",
                                                               "waits_for": ["W-nope"]}, c)
    out = tools.submit(w.db, second, "release", {"reason": "missing_dependency", "note": "needs the store",
                                                 "waits_for": [first]}, c)
    now = w.item(second)
    assert out["status"] == "queued" and now["status"] == "queued" and now["dependsOn"] == [first] and now["lease"] is None
    assert [x["_id"] for x in queue.next_ready(w.db)] == [first]


def test_work_released_for_a_missing_dependency_comes_back_when_its_earlier_siblings_land(w):
    """What happened on 2026-11-24: three children queued at once, the second and third released before the first landed."""
    parent = queue.request(w.db, "the token field")["_id"]
    a, b, c = [queue.request(w.db, t, source="split", parent=parent)["_id"] for t in ("element map", "the store", "the field")]
    w.db.work_items.update_one({"_id": parent}, {"$set": {"status": "released", "release": {
        "reason": "needs_split", "note": "three, in order", "children": [a, b, c]}}})
    for x in (b, c):
        queue.take(w.db, x, "T")
        queue.release(w.db, x, "missing_dependency", "the one before it has not landed")
    assert queue.tend(w.db) == [], "nothing has landed yet"
    for s in ("designed", "examined", "preflight", "building", "checking", "applied", "observed", "done"):
        queue.transition(w.db, a, s)
    assert sorted(queue.tend(w.db) + queue.tend(w.db)) == sorted([(b, "requeued"), (c, "requeued")])
    assert w.item(b)["status"] == "queued" and w.item(b)["dependsOn"] == [] and w.item(b)["element"] == "conductor"
    assert w.item(c)["dependsOn"] == [b] and [x["_id"] for x in queue.next_ready(w.db)] == [b]
    assert queue.tend(w.db) == [], "revived once, not in a loop"
    queue.take(w.db, b, "T2")
    queue.release(w.db, b, "out_of_budget", "gave up")
    assert queue.tend(w.db) == [(c, "blocked")] and w.item(c)["blockedOn"] == "dependency"


def test_a_planning_turn_hands_back_ordered_requests_and_questions_for_the_director(w):
    assert queue.may_plan(w.db) == (True, "")
    plan = queue.plan_item(w.db)["_id"]
    assert queue.may_plan(w.db)[0] is False
    c = w.turn("conductor", plan)
    assert queue.may_plan(w.db)[0] is False
    seen = tools.brief(w.db, "conductor", plan, c)
    assert seen["you_may_submit"] == ["plan"] and "roadmap" in seen["this_is_a_planning_turn"] and seen["landed"] == []
    assert "planning item" in tools.submit(w.db, plan, "design", {}, c)["refused"]
    assert "refused" in tools.submit(w.db, plan, "plan", {"note": "x", "requests": [{"request": f"r{n}"} for n in range(6)]}, c)
    assert "refused" in tools.submit(w.db, plan, "plan", {"note": "x", "requests": [{"request": "a", "after": [3]}]}, c)
    out = tools.submit(w.db, plan, "plan", {"note": "the store is next on the roadmap", "requests": [
        {"request": "build the secrets store"}, {"request": "the token field"}, {"request": "pin mcp", "after": []}],
        "questions": [{"question": "What should the idea page show instead of the tray?", "then": "change the Cover tab",
                       "options": [{"label": "An empty shell tab", "means": "The tab stays, and says a shell comes later."},
                                   {"label": "Hide the tab", "means": "The tab disappears until shells are built."}],
                       "recommended": 0, "because": "People keep their bearings when a tab does not vanish."}]}, c)
    kids = [w.item(k) for k in out["children"]]
    assert [k["dependsOn"] for k in kids] == [[], [kids[0]["_id"]], []] and all(k["source"] == "plan" for k in kids)
    q = w.item(out["questions"][0])
    assert [o["label"] for o in q["card"]["options"]] == ["An empty shell tab", "Hide the tab"] and q["card"]["recommended"] == 0
    assert q["status"] == "blocked" and q["blockedOn"] == "director" and q["kind"] == "question"
    assert w.item(plan)["status"] == "released" and w.item(plan)["release"]["reason"] == "planned"
    from swarm import views
    o = views.overview(w.db)
    assert o["needsYou"][0]["isQuestion"] and "Your answer" in o["needsYou"][0]["need"]
    assert plan not in [r["id"] for r in o["queue"]["closed"]], "a plan lives on in its children"
    with pytest.raises(queue.QueueError):
        queue.unblock(w.db, q["_id"], "director", " ")
    back = queue.unblock(w.db, q["_id"], "director", "show the shell tab, empty until M3")
    assert back["status"] == "queued" and "show the shell tab" in back["request"] and back["kind"] is None
    assert "change the Cover tab" in tools.brief(w.db, "conductor", q["_id"], w.turn("conductor", q["_id"]))["request"]


def test_the_swarm_plans_again_only_after_something_landed(w):
    plan = queue.plan_item(w.db)["_id"]
    tools.submit(w.db, plan, "plan", {"note": "nothing left that I can do without the director"}, w.turn("conductor", plan))
    ok, why = queue.may_plan(w.db)
    assert ok is False and "has not led to anything landing" in why, "an empty plan is not asked for again and again"
    i = w.handed_off({"pkg/triple.py": GOOD})
    assert queue.may_plan(w.db) == (False, "work is still in the queue")
    assert w.judge(i)["status"] == "done" and queue.may_plan(w.db) == (True, "")


# -- an approval given after other work has landed (the Approve button that did nothing, 2026-11-25) -----------

def high(w):
    weaker = "def double(x):\n    return x * 2\n"
    i = w.handed_off({"pkg/triple.py": GOOD, "pkg/__init__.py": weaker}, files=("pkg/triple.py", "pkg/__init__.py"))
    assert w.judge(i)["status"] == "awaiting_director"
    return i


def finish(w):
    return apply.finish_approvals(w.db, repo=w.repo, worktrees=w.wts, caps=("unit",), log_dir=w.logs)


def test_an_approved_change_is_brought_up_to_date_checked_again_and_merged(w):
    i = high(w)
    (w.repo / "web/page.html").write_text("<p>landed while it waited</p>\n")
    git(w.repo, "commit", "-qam", "something else landed while it waited for the director")
    assert finish(w) == [], "nothing happens until the director says yes"
    apply.approve(w.db, i)
    done = finish(w)[0]
    assert done["status"] == "done" and "raise ValueError" not in (w.repo / "pkg/__init__.py").read_text()
    assert "landed while it waited" in (w.repo / "web/page.html").read_text() and git(w.repo, "status", "--short") == ""
    assert "cascade_after_approval" in [e["kind"] for e in done["evidence"]], "checked again against what landed"
    assert finish(w) == []


def test_an_approved_change_that_conflicts_goes_back_to_be_rebuilt_and_says_so(w):
    i = high(w)
    (w.repo / "pkg/triple.py").write_text("def triple(x):\n    return x + x + x\n")
    git(w.repo, "add", "-A")
    git(w.repo, "commit", "-qm", "the same file landed another way while it waited")
    apply.approve(w.db, i)
    back = finish(w)[0]
    assert back["status"] == "examined" and back["card"] is None and not apply.approved(back)
    assert "approved, but not merged" in back["decisions"][-1]["what"] and "conflicts" in back["decisions"][-1]["what"]
    assert "x + x + x" in (w.repo / "pkg/triple.py").read_text() and git(w.repo, "status", "--short") == ""
    assert finish(w) == [], "it is not tried again every tick"
    from swarm import views
    assert views.came_back(back).startswith("You approved an earlier version")
    assert [x["_id"] for x in queue.next_ready(w.db)] == [i], "the builder picks it up again"


def test_the_conductor_sees_the_live_space_test_and_nothing_secret(w, monkeypatch):
    import json
    monkeypatch.setattr(tools, "ROOT", w.repo)

    def brief(agent):
        i = queue.request(w.db, "look at the Space test")["_id"]
        return tools.brief(w.db, agent, i, w.turn(agent, i))

    assert brief("conductor")["space_test"] == {"state": "never_run"}
    results = w.repo / "data" / "m2a" / "results.json"
    results.parent.mkdir(parents=True)
    results.write_text("[not json")
    assert brief("conductor")["space_test"] == {"state": "never_run"}
    sent = {"api_name": "/infer", "prompt": "a secret prompt", "params": {"steps": 20, "api_key": "x", "auth": "hf_abc"}}
    results.write_text(json.dumps({"rows": [
        {"space": "a/s", "seed": 1, "ok": True, "proportion_error_pct": 2.0, "outline_overlap": 0.5, "seconds": 4.0,
         "call_ok": True, "call_error": None, "sent": sent, "file": "/tmp/p.png"},
        {"space": "a/s", "seed": 2, "ok": False, "seconds": 9.0, "call_ok": False, "call_error": "boom", "sent": sent},
        {"space": "b/s", "seed": 1, "ok": False, "error": "picture missing"}]}))
    st = brief("conductor")["space_test"]
    assert st["state"] == "finished" and "+00:00" in st["modified"]
    assert st["rows"][0]["sent"] == {"api_name": "/infer", "params": {"steps": 20}}
    assert st["rows"][2]["sent"] is None and st["rows"][2]["outline_overlap"] is None
    assert st["spaces"] == [
        {"space": "a/s", "mean_proportion_error_pct": 2.0, "mean_outline_overlap": 0.5, "mean_seconds": 4.0,
         "calls_ok": 1, "calls": 2},
        {"space": "b/s", "mean_proportion_error_pct": None, "mean_outline_overlap": None, "mean_seconds": None,
         "calls_ok": 0, "calls": 1}]
    text = json.dumps(st)
    assert "secret prompt" not in text and "hf_abc" not in text and "/tmp/p.png" not in text
    assert "space_test" not in brief("examiner") and "space_test" not in brief("platform")


def test_the_page_is_told_a_change_is_approved_and_on_its_way(w):
    from swarm import views
    i = high(w)
    assert views.overview(w.db)["decisions"][0]["approved"] is False
    apply.approve(w.db, i)
    d = views.overview(w.db)["decisions"][0]
    assert d["approved"] is True and d["cameBack"] is None


# -- 2026-11-26: the Conductor writes a spec, the builder writes its own test, no Examiner turn ------------------

SPEC = {"title": "triple", "element": "platform", "complexity": "standard", "files": ["pkg/triple.py"],
        "done_when": "pkg.triple.triple(3) returns 9 and triple(0) returns 0.",
        "plain": "Numbers can now be tripled as well as doubled.", "notice": "swarm"}


def specced(w, **over):
    it = queue.request(w.db, "add a triple function")
    out = tools.submit(w.db, it["_id"], "design", {**SPEC, **over}, w.turn("conductor", it["_id"]))
    assert out.get("status") == "examined", out
    return it["_id"]


def building(w, i):
    c = w.turn("platform", i, "preflight")
    assert tools.submit(w.db, i, "approach", {"approach": "add pkg/triple.py with a pure function returning three times its input"}, c)["accepted"]
    return c


def write(w, i, path, text):
    f = w.wts / i / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


def test_a_spec_is_ready_to_build_with_no_test_and_no_examiner_turn(w):
    i = specced(w)
    it = w.item(i)
    assert it["status"] == "examined" and it["testBy"] == "builder" and it["acceptance"]["source"] == ""
    assert it["acceptance"]["test"].startswith("tests/acceptance/test_w_") and it["acceptance"]["expected"].startswith("pkg.triple")
    assert supervisor.turn_for(it) == ("platform", "preflight")
    b = tools.brief(w.db, "platform", i, building(w, i))
    assert "you_write_the_test" in b and b["done_when"] == SPEC["done_when"]
    bad = queue.request(w.db, "x")
    out = tools.submit(w.db, bad["_id"], "design", {**SPEC, "done_when": "works"}, w.turn("conductor", bad["_id"]))
    assert "done" in out["refused"]


def test_the_builder_writes_its_test_and_code_refuses_one_that_proves_nothing(w):
    i = specced(w)
    c = building(w, i)
    path = w.item(i)["acceptance"]["test"]
    write(w, i, "pkg/triple.py", GOOD)
    assert "write your test" in tools.submit(w.db, i, "handoff", {"result": "added it"}, c)["refused"]
    write(w, i, path, EMPTY)
    out = tools.submit(w.db, i, "handoff", {"result": "added it"}, c)
    assert "proves nothing" in out["refused"] and w.item(i)["status"] == "building"
    write(w, i, path, ACC)
    assert tools.submit(w.db, i, "handoff", {"result": "added it"}, c)["status"] == "checking"
    it = w.item(i)
    assert it["acceptance"]["source"] == ACC and queue.acceptance_intact(it) and it["acceptance"]["examinedBy"] == "code"
    assert any(e["kind"] == "fails_before_build" for e in it["evidence"])
    done = w.judge(i)
    assert done["status"] == "done" and done["urgency"] == "low", (done["status"], done.get("urgencyReasons"), done.get("lastCheck"))
    assert (w.repo / "pkg/triple.py").read_text() == GOOD and (w.repo / path).read_text() == ACC


def test_a_hard_items_test_is_read_by_the_conductor_before_it_lands(w):
    i = specced(w, complexity="hard")
    c = building(w, i)
    write(w, i, "pkg/triple.py", GOOD)
    write(w, i, w.item(i)["acceptance"]["test"], ACC)
    assert tools.submit(w.db, i, "handoff", {"result": "added it"}, c)["status"] == "checking"
    waiting = w.judge(i)
    assert waiting["status"] == "designed" and not (w.repo / "pkg/triple.py").exists(), "nothing lands before the read"
    assert supervisor.turn_for(waiting) == ("conductor", None)
    c2 = w.turn("conductor", i)
    b = tools.brief(w.db, "conductor", i, c2)
    assert b["you_may_submit"] == ["examined"] and b["test"]["source"] == ACC and "read_the_builders_test" in b
    assert tools.submit(w.db, i, "examined", {"accept": True, "reason": "it checks the real behaviour"}, c2)["status"] == "checking"
    assert w.judge(i)["status"] == "done"

    j = specced(w, complexity="hard", files=["pkg/quad.py"], title="quad")
    c = building(w, j)
    write(w, j, "pkg/quad.py", "def quad(x):\n    return x * 4\n")
    write(w, j, w.item(j)["acceptance"]["test"], "from pkg.quad import quad\n\n\ndef test_quad():\n    assert quad(1) == 4\n")
    tools.submit(w.db, j, "handoff", {"result": "added it"}, c)
    w.judge(j)
    out = tools.submit(w.db, j, "examined", {"accept": False, "reason": "one case is not enough"}, w.turn("conductor", j))
    assert out["status"] == "examined" and supervisor.turn_for(w.item(j)) == ("platform", "preflight")
    assert any("one case" in r for r in tools.brief(w.db, "platform", j, w.turn("platform", j, "preflight"))["earlier_tests_refused"])


def test_a_planning_turn_hands_back_ready_specs(w):
    plan = queue.plan_item(w.db)
    c = w.turn("conductor", plan["_id"])
    assert "ready spec" in tools.brief(w.db, "conductor", plan["_id"], c)["this_is_a_planning_turn"]
    out = tools.submit(w.db, plan["_id"], "plan", {"note": "next", "requests": [
        {"request": "add a triple function", **SPEC}, {"request": "something not yet clear"}]}, c)
    assert out.get("accepted"), out
    kids = sorted(w.db.work_items.find({"parent": plan["_id"]}), key=lambda i: i["createdAt"])
    assert [k["status"] for k in kids] == ["examined", "queued"] and kids[0]["testBy"] == "builder"
    assert kids[0]["element"] == "platform" and kids[1]["dependsOn"] == [kids[0]["_id"]]


def test_the_conductor_writes_the_directors_card_and_no_turn_goes_to_the_examiner(w):
    assert supervisor.turn_for({"status": "awaiting_director"}) == ("conductor", None)
    assert supervisor.turn_for({"status": "blocked"}) == ("conductor", None)
    assert supervisor.turn_for({"status": "designed", "testBy": "builder"}) == ("conductor", None)
    assert supervisor.turn_for({"status": "designed"}) == ("examiner", None), "an old item with a conductor-written test still gets its read"


def test_the_conductor_runs_the_space_test_itself_and_never_sees_a_token(w):
    import io
    import json as _json
    it = queue.request(w.db, "compare the Spaces")
    c = w.turn("conductor", it["_id"])
    assert "asking_the_director" in tools.brief(w.db, "conductor", it["_id"], c)
    calls = []

    class Reply(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, timeout):
        calls.append((req.get_method(), req.full_url.split("7610")[-1]))
        if req.get_method() == "POST":
            return Reply(b'{"state": "running"}')
        return Reply(_json.dumps({"state": "done", "error": None, "spaces": [
            {"space": "a/kontext", "calls": 3, "calls_ok": 3}, {"space": "b/klein", "calls": 3, "calls_ok": 0}]}).encode())
    out = tools._run_space_test(c, wait=5, opener=opener)["output"]
    assert calls[0] == ("POST", "/space-test/run") and calls[1] == ("GET", "/space-test")
    assert "Space test done" in out and "a/kontext: 3 of 3 calls worked" in out and "b/klein: 0 of 3" in out
    with pytest.raises(tools.ToolError):
        tools._run_space_test({**c, "agent": "viewer"}, opener=opener)

    def down(req, timeout):
        raise OSError("refused")
    assert "did not answer" in tools._run_space_test(c, wait=1, opener=down)["output"]
