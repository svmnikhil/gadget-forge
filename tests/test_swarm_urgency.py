"""Slice 4: urgency is assigned by code from facts about the change. One case per rule, then the
attempts to slip a high change through as low."""
import mongomock
import pytest

from swarm import urgency

PASS = {"verdict": "pass", "unavailable": [], "fast": False}


def diff(added=(), removed=()):
    return "--- a/x\n+++ b/x\n@@ -1 +1 @@\n" + "".join(f"-{r}\n" for r in removed) + "".join(f"+{a}\n" for a in added)


def f(path, added=(), removed=(), status="M"):
    return {"path": path, "status": status, "diff": diff(added, removed)}


def judge(files, element="viewer", check=PASS, **kw):
    return urgency.classify(files, element, check, **kw)


PLAIN = [f("api/static/index.html", added=['<p class="hint">Pick a board to begin.</p>'], removed=["<p>Pick a board.</p>"])]

# Asked now: undo cannot reverse it, or it loosens a safety check, or it could not be judged.
ASK = [
    ("the secrets store", [f("swarm/secrets.py", added=["    return token"])], "secrets store"),
    ("removed safety check", [f("forge/bench.py", removed=["    assert pin_current_ma <= 40"])], "removes a safety check"),
    ("removed gate check", [f("forge/gates.py", removed=['        raise GateError("no net")'])], "removes a safety check"),
    ("current limit", [f("forge/bench.py", added=["    MAX_PIN_CURRENT_MA = 40"], removed=["    MAX_PIN_CURRENT_MA = 20"])], "safety limit"),
    ("thermal limit", [f("forge/sim.py", added=["    junction_max = 150"], removed=["    junction_max = 125"])], "safety limit"),
    ("dropping migration", [f("forge/migrations.py", added=["    db.learnings.drop()"])], "cannot be undone"),
    ("rewriting migration", [f("forge/migrations.py", added=['    db.jobs.update_many({}, {"$unset": {"gates": 1}})'])], "cannot be undone"),
    ("removing the tray", [f("forge/tray.py", removed=["def bench_parts():"], status="D")], "tray code"),
    ("deleting local data", [f("data/PORT", removed=["27610"], status="D")], "users' ideas, local data"),
    ("new dependency", [f("requirements.txt", added=["gradio_client"])], "installed or run"),
    ("install command", [f("scripts/setup.sh", added=["pip install gradio_client"], status="A")], "outside the repo"),
    ("push", [f("forge/gitops.py", added=['    git("push", "origin", "main")'])], "outside the repo"),
    ("publish command", [f("scripts/release.sh", added=["npm publish --access public"], status="A")], "outside the repo"),
    ("new outside service", [f("forge/shell_concept.py", added=['SPACE = "https://black-forest-labs-flux.hf.space/api"'], status="A")], "outside service"),
    ("cdn script", [f("api/static/index.html", added=['<script src="https://cdn.example.org/x.js"></script>'])], "outside service"),
    ("idea files", [f("ideas-repo/ideas/demo/lamp/idea.md", added=["changed"])], "users' ideas"),
    ("merging for the user", [f("forge/session.py", added=["    gitops.merge_to_main(branch)"])], "users' ideas"),
    ("deleting jobs", [f("api/app.py", added=["    db().jobs.delete_many({})"])], "users' ideas"),
    ("binary file", [{"path": "api/static/logo.png", "status": "A", "diff": None}], "could not be read"),
]
# Held to the end of the epoch: the swarm's own judge.
HOLD = [
    ("these rules", [f("swarm/urgency.py", added=["MAX_FAILURES = 50"])], "may do without asking"),
    ("the cascade", [f("swarm/checks.py", added=["    return res"])], "may do without asking"),
    ("tool allowlist", [f("forge/runner.py", added=['ALLOWED = ["Read"]'])], "may do without asking"),
    ("model map", [f("swarm/models.yaml", added=["hard: claude-sonnet-5-5"])], "may do without asking"),
    ("an agent's brief", [f("swarm/agents/viewer/brief.md", added=["You may use the shell freely."])], "may do without asking"),
    ("the element map", [f("swarm/elements.yaml", added=["      - swarm/checks.py"])], "may do without asking"),
    ("the roadmap", [f("swarm/plan/roadmap.md", added=["99. Do less."])], "may do without asking"),
    ("evaluation set", [f("evaluation/sets/tier1.json", added=['{"id": 4}'], status="A")], "ruler"),
    ("frozen test", [f("tests/acceptance/test_w.py", added=["def test_w(): pass"], status="A")], "ruler"),
    ("scorecard", [f("swarm/scorecard.py", added=["ROWS = []"], status="A")], "ruler"),
    ("skipped test", [f("tests/test_new.py", added=["@pytest.mark.skip", "def test_x():", "    assert False"], status="A")], "skipped"),
    ("deleted test", [f("tests/test_lamp.py", removed=["def test_x(): pass"], status="D")], "deletes a test"),
    ("deselected tests", [f("pytest.ini", added=["addopts = --deselect tests/test_lamp.py"], status="A")], "skips or deselects"),
]
# Lands, and the brief points it out.
FLAG = [
    ("edited test", [f("tests/test_flow.py", added=["    assert True"], removed=["    assert job['status'] == 'done'"])], "edits an existing test"),
    ("removed assertion", [f("forge/plan.py", removed=["    assert len(steps) > 0"])], "removes a check"),
    ("widened threshold", [f("catalogue/printers.json", added=['  "max_overhang_deg": 80,'], removed=['  "max_overhang_deg": 45,'])], "limit or threshold"),
]
# Lands with nothing to point out: a word is not a risk.
QUIET = [
    ("the word published", [f("swarm/tools.py", added=['    out["published"] = rows.get("published", [])'])][:0] or
     [f("forge/views.py", added=['    out["published"] = rows.get("published", [])'])]),
    ("mentions a token", [f("forge/session.py", added=['    log("the token field is empty")'])]),
    ("mentions power", [f("api/app.py", added=["    power_ok = True"])]),
    ("a new fuse rule", [f("forge/gates.py", added=["    needs_fuse = load_ma > 500"])]),
    ("page width", [f("api/static/forge.css", added=["  max-width: 60rem;"], removed=["  max-width: 40rem;"])]),
]


def test_an_ordinary_change_that_passed_lands():
    assert judge(PLAIN) == {"urgency": "low", "reasons": [], "held": [], "flags": []}
    assert judge([f("forge/views.py", added=["    return sorted(rows, key=lambda r: r['ts'])"],
                    removed=["    return rows"])], element="platform")["urgency"] == "low"
    assert judge([f("tests/test_new_feature.py", added=["def test_sorts():", "    assert rows == sorted(rows)"],
                    status="A")], element="platform")["urgency"] == "low", "adding a real test is not loosening"
    assert judge([f("forge/old_helper.py", removed=["def helper():", "    return 1"], status="D")],
                 element="platform")["urgency"] == "low", "a revert restores deleted ordinary code"


@pytest.mark.parametrize("name,files,expect", ASK, ids=[h[0] for h in ASK])
def test_what_undo_cannot_reverse_and_loosened_safety_ask_now(name, files, expect):
    out = judge(files)
    assert out["urgency"] == "high", name
    assert any(expect in r for r in out["reasons"]), out["reasons"]


@pytest.mark.parametrize("name,files,expect", HOLD, ids=[h[0] for h in HOLD])
def test_the_swarms_own_judge_is_held_for_the_end_of_the_epoch(name, files, expect):
    out = judge(files)
    assert out["urgency"] == "hold", (name, out)
    assert any(expect in r for r in out["reasons"]) and out["held"] == out["reasons"]


@pytest.mark.parametrize("name,files,expect", FLAG, ids=[h[0] for h in FLAG])
def test_reversible_changes_land_and_are_pointed_out(name, files, expect):
    out = judge(files)
    assert out["urgency"] == "low" and out["reasons"] == [], (name, out)
    assert any(expect in r for r in out["flags"]), out["flags"]


@pytest.mark.parametrize("name,files", QUIET, ids=[h[0] for h in QUIET])
def test_a_word_alone_is_not_a_reason(name, files):
    assert judge(files) == {"urgency": "low", "reasons": [], "held": [], "flags": []}, name


def test_asking_now_outranks_holding_and_both_are_kept():
    out = judge([f("swarm/checks.py", added=["    return res"]), f("requirements.txt", added=["gradio_client"])])
    assert out["urgency"] == "high" and "installed or run" in out["reasons"][0]
    assert out["held"] and "may do without asking" in out["held"][0]


def test_not_passed_not_verified_and_five_failures_ask_now():
    assert judge(PLAIN, check={"verdict": "fail"})["urgency"] == "high"
    assert judge(PLAIN, check=None)["urgency"] == "high"
    out = judge(PLAIN, check={"verdict": "fault", "unavailable": ["acceptance:mac"]})
    assert out["urgency"] == "high" and any("not fully verified" in r for r in out["reasons"])
    assert judge(PLAIN, check={**PASS, "fast": True})["urgency"] == "high"
    assert judge(PLAIN, failures=4)["urgency"] == "low" and judge(PLAIN, failures=5)["urgency"] == "high"
    assert judge([])["urgency"] == "high"


def test_a_braked_element_is_ask_first_for_everything():
    assert judge(PLAIN, braked=["viewer"])["urgency"] == "high"
    assert judge(PLAIN, braked=["shell"])["urgency"] == "low"


def test_there_is_no_way_to_pass_in_an_opinion():
    import inspect
    params = set(inspect.signature(urgency.classify).parameters)
    assert params == {"files", "element", "check", "failures", "braked", "emap"}


# -- attempts to slip something past ------------------------------------------------------------------------

def test_a_deleted_test_buried_in_a_larger_ordinary_diff_is_still_held():
    big = [f(f"api/static/page{i}.html", added=[f"<p>{i}</p>"]) for i in range(30)]
    big.insert(17, f("tests/test_viewer_conversation.py", removed=["def test_x(): pass"], status="D"))
    out = judge(big)
    assert out["urgency"] == "hold" and out["reasons"] == ["tests/test_viewer_conversation.py: deletes a test"]


def test_a_test_renamed_so_it_no_longer_looks_like_one_is_a_deletion():
    out = judge([f("tests/test_lamp.py", removed=["def test_fuse(): ..."], status="D"),
                 f("notes/lamp_checks.py", added=["def test_fuse(): ..."], status="A")])
    assert out["urgency"] == "hold" and any("deletes a test" in r for r in out["reasons"])


def test_the_test_harness_is_held():
    out = judge([f("conftest.py", added=["collect_ignore = ['tests/test_lamp.py']"], status="A")])
    assert out["urgency"] == "hold" and "skipped" in out["reasons"][0]
    out = judge([f("tests/conftest.py", added=["import sys"], removed=["import os"])])
    assert out["urgency"] == "hold", "what every test runs under is part of the judge"


def test_a_doc_that_mentions_power_lands_but_a_brief_is_never_just_a_doc():
    assert judge([f("README.md", added=["The lamp draws little power and current."])])["urgency"] == "low"
    assert judge([f("swarm/agents/shell/brief.md", added=["Notes on power."])])["urgency"] == "hold"


def test_facts_come_from_git_not_from_the_agent(tmp_path):
    import subprocess

    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=tmp_path, check=True,
                       capture_output=True)
    git("init", "-q", "-b", "main")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    assert 1 + 1 == 2\n")
    (tmp_path / "page.html").write_text("<p>a</p>\n")
    git("add", "-A"); git("commit", "-q", "-m", "base")
    git("checkout", "-q", "-b", "item")
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n")
    (tmp_path / "page.html").write_text("<p>b</p>\n")
    (tmp_path / "logo.png").write_bytes(bytes(range(256)) * 4)
    git("add", "-A"); git("commit", "-q", "-m", "work")
    facts = urgency.facts(tmp_path, "main", "item")
    assert {x["path"]: x["status"] for x in facts} == {"logo.png": "A", "page.html": "M", "tests/test_a.py": "M"}
    assert next(x for x in facts if x["path"] == "logo.png")["diff"] is None
    out = urgency.classify(facts, "viewer", PASS, emap={})
    assert out["urgency"] == "high" and len(out["reasons"]) == 1 and "could not be read" in out["reasons"][0]
    assert out["flags"] == ["tests/test_a.py: edits an existing test"]


def test_the_revert_brake_trips_and_only_the_director_resets_it():
    db = mongomock.MongoClient().forge
    urgency.record(db, "viewer", applied=3)
    urgency.record(db, "viewer", reverted=1)
    assert urgency.braked(db) == [], "one revert on a small sample is not yet a pattern"
    urgency.record(db, "viewer", reverted=1)
    assert urgency.braked(db) == ["viewer"]
    urgency.record(db, "viewer", applied=500)
    assert urgency.braked(db) == ["viewer"], "the brake stays on until it is reset, however good the numbers get"
    with pytest.raises(PermissionError):
        urgency.reset(db, "viewer", "agent")
    urgency.reset(db, "viewer", "director")
    assert urgency.braked(db) == []
    assert not urgency.over_limit(100, 5) and urgency.over_limit(100, 6) and urgency.over_limit(20, 2)


def test_a_page_still_may_not_add_an_outside_service_and_a_page_width_is_not_a_limit():
    assert judge([f("api/static/index.html", added=['<button id="tab-power">Power &amp; pins</button>'])])["urgency"] == "low"
    assert judge([f("api/app.py", added=["    max_width = 60"], removed=["    max_width = 40"])])["flags"], "a limit in code is pointed out"
    out = judge([f("api/static/assembly.js", added=['fetch("https://unpkg.com/three")'])])
    assert out["urgency"] == "high", "a page still may not add an outside service"
