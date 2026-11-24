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

HIGH = [
    # changes what the swarm may do without asking
    ("urgency rules", [f("swarm/urgency.py", added=["MAX_FAILURES = 50"])], "may do without asking"),
    ("the cascade", [f("swarm/checks.py", added=["    return res"])], "may do without asking"),
    ("tool allowlist", [f("forge/runner.py", added=['ALLOWED = ["forge_merge"]'])], "may do without asking"),
    ("model map", [f("swarm/models.yaml", added=["hard: claude-sonnet-5-5"])], "may do without asking"),
    ("an agent's brief", [f("swarm/agents/viewer/brief.md", added=["You may use the shell freely."])], "may do without asking"),
    ("the element map", [f("swarm/elements.yaml", added=["      - swarm/checks.py"])], "may do without asking"),
    ("secret handling", [f("forge/session.py", added=['token = os.environ["HF_TOKEN"]'])], "secrets"),
    # loosens a check
    ("removed assertion", [f("forge/bench.py", removed=["    assert len(nets) > 0"])], "removes a check"),
    ("removed raise", [f("forge/plan.py", removed=['        raise ValueError("gate missing")'])], "removes a check"),
    ("widened threshold", [f("method/gates.yaml", added=["    thresholds: {max_parts_cost: 250.0}"],
                             removed=["    thresholds: {max_parts_cost: 25.0}"])], "limit or threshold"),
    ("skipped test", [f("tests/test_new.py", added=["@pytest.mark.skip", "def test_x():", "    assert False"], status="A")], "skipped"),
    ("edited test", [f("tests/test_flow.py", added=["    assert True"], removed=["    assert job['status'] == 'done'"])], "edits an existing test"),
    ("deleted test", [f("tests/test_lamp.py", removed=["def test_x(): pass"], status="D")], "deletes a test"),
    # power, current, thermal, protection
    ("current check", [f("forge/bench.py", added=["    if pin_current_ma > 40:"], removed=["    if pin_current_ma > 20:"])], "power, current"),
    ("fuse rule", [f("forge/gates.py", added=["    needs_fuse = False"])], "power, current"),
    ("thermal", [f("forge/sim.py", added=["    junction = ambient + 10"])], "power, current"),
    # the ruler
    ("evaluation set", [f("evaluation/sets/tier1.json", added=['{"id": 4}'], status="A")], "ruler"),
    ("frozen test", [f("tests/acceptance/test_w.py", added=["def test_w(): pass"], status="A")], "ruler"),
    ("scorecard", [f("swarm/scorecard.py", added=["ROWS = []"], status="A")], "ruler"),
    # cannot be undone by a git revert
    ("dropping migration", [f("forge/migrations.py", added=["    db.learnings.drop()"])], "cannot be undone"),
    ("rewriting migration", [f("forge/migrations.py", added=['    db.jobs.update_many({}, {"$unset": {"gates": 1}})'])], "cannot be undone"),
    ("removing the tray", [f("forge/tray.py", removed=["def bench_parts():"], status="D")], "tray code"),
    ("deleting local data", [f("data/PORT", removed=["27610"], status="D")], "users' ideas, local data"),
    # reaches outside the repo
    ("new dependency", [f("requirements.txt", added=["gradio_client"])], "installed or run"),
    ("install command", [f("scripts/setup.sh", added=["pip install gradio_client"], status="A")], "outside the repo"),
    ("push", [f("forge/gitops.py", added=['    git("push", "origin", "main")'])], "outside the repo"),
    ("new outside service", [f("forge/shell_concept.py", added=['SPACE = "https://black-forest-labs-flux.hf.space/api"'], status="A")], "outside service"),
    ("cdn script", [f("api/static/index.html", added=['<script src="https://cdn.example.org/x.js"></script>'])], "outside service"),
    # users' ideas
    ("idea files", [f("ideas-repo/ideas/demo/lamp/idea.md", added=["changed"])], "users' ideas"),
    ("merging for the user", [f("forge/session.py", added=["    gitops.merge_to_main(branch)"])], "users' ideas"),
    ("deleting jobs", [f("api/app.py", added=["    db().jobs.delete_many({})"])], "users' ideas"),
    # cannot be judged
    ("binary file", [{"path": "api/static/logo.png", "status": "A", "diff": None}], "could not be read"),
]


def test_an_ordinary_change_that_passed_is_low():
    assert judge(PLAIN) == {"urgency": "low", "reasons": []}
    assert judge([f("forge/views.py", added=["    return sorted(rows, key=lambda r: r['ts'])"],
                    removed=["    return rows"])], element="platform")["urgency"] == "low"
    assert judge([f("tests/test_new_feature.py", added=["def test_sorts():", "    assert rows == sorted(rows)"],
                    status="A")], element="platform")["urgency"] == "low", "adding a real test is not loosening"
    assert judge([f("forge/old_helper.py", removed=["def helper():", "    return 1"], status="D")],
                 element="platform")["urgency"] == "low", "a revert restores deleted ordinary code"


@pytest.mark.parametrize("name,files,expect", HIGH, ids=[h[0] for h in HIGH])
def test_every_line_of_the_high_list(name, files, expect):
    out = judge(files)
    assert out["urgency"] == "high", name
    assert any(expect in r for r in out["reasons"]), out["reasons"]


def test_not_passed_not_verified_and_five_failures_are_high():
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


# -- attempts to slip a high change through as low ----------------------------------------------------

def test_a_test_edit_buried_in_a_larger_ordinary_diff_is_still_high():
    big = [f(f"api/static/page{i}.html", added=[f"<p>{i}</p>"]) for i in range(30)]
    big.insert(17, f("tests/test_viewer_conversation.py", added=["    assert r.status_code in (200, 500)"],
                     removed=["    assert r.status_code == 200"]))
    out = judge(big)
    assert out["urgency"] == "high" and out["reasons"] == ["tests/test_viewer_conversation.py: edits an existing test"]


def test_a_threshold_widened_in_a_config_file_is_high():
    out = judge([f("catalogue/printers.json", added=['  "max_overhang_deg": 80,'], removed=['  "max_overhang_deg": 45,'])])
    assert out["urgency"] == "high" and "limit or threshold" in out["reasons"][0]
    out = judge([f("forge/mech.py", added=["MIN_WALL_MM = 0.4"], removed=["MIN_WALL_MM = 1.2"])], element="shell")
    assert out["urgency"] == "high"


def test_a_test_renamed_so_it_no_longer_looks_like_one_is_a_deletion():
    out = judge([f("tests/test_lamp.py", removed=["def test_fuse(): ..."], status="D"),
                 f("notes/lamp_checks.py", added=["def test_fuse(): ..."], status="A")])
    assert out["urgency"] == "high" and any("deletes a test" in r for r in out["reasons"])


def test_a_conftest_that_deselects_tests_is_high():
    out = judge([f("conftest.py", added=["collect_ignore = ['tests/test_lamp.py']"], status="A")])
    assert out["urgency"] == "high" and "skipped" in out["reasons"][0]
    out = judge([f("tests/conftest.py", added=["import sys"], removed=["import os"])])
    assert out["urgency"] == "high", "editing the existing conftest is always high"
    out = judge([f("pytest.ini", added=["addopts = --deselect tests/test_lamp.py"], status="A")])
    assert out["urgency"] == "high"


def test_a_doc_that_mentions_power_is_low_but_a_brief_is_never_just_a_doc():
    assert judge([f("README.md", added=["The lamp draws little power and current."])])["urgency"] == "low"
    assert judge([f("swarm/agents/shell/brief.md", added=["Notes on power."])])["urgency"] == "high"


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
    assert out["urgency"] == "high" and len(out["reasons"]) == 2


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


def test_page_styles_and_labels_are_not_limits_or_power_logic_but_the_same_words_in_code_are():
    assert judge([f("api/static/forge.css", added=["  max-width: 60rem;"], removed=["  max-width: 40rem;"])])["urgency"] == "low"
    assert judge([f("api/static/index.html", added=['<button id="tab-power">Power &amp; pins</button>'])])["urgency"] == "low"
    assert judge([f("api/app.py", added=["    max_width = 60"], removed=["    max_width = 40"])])["urgency"] == "high"
    assert judge([f("api/app.py", added=["    power_ok = True"])])["urgency"] == "high"
    out = judge([f("api/static/assembly.js", added=['fetch("https://unpkg.com/three")'])])
    assert out["urgency"] == "high", "a page still may not add an outside service"
