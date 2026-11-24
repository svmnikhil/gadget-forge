"""Slice 3: the check cascade, run against a small throwaway repository."""
import subprocess
import textwrap

import pytest

from swarm import checks, queue

ELEMENTS = """
elements:
  platform: {files: ['pkg/**', 'tests/test_pkg.py', 'swarm/elements.yaml', 'conftest.py'], tests: [tests/test_pkg.py]}
  viewer: {files: ['web/**'], tests: []}
  evaluation: {files: ['judge/**', 'tests/acceptance/**'], tests: []}
"""
ACC_PATH = "tests/acceptance/test_triple.py"
ACC = "from pkg.triple import triple\n\n\ndef test_triple():\n    assert triple(3) == 9\n"


def git(repo, *args):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, capture_output=True,
                       text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def write(repo, files):
    for path, text in files.items():
        f = repo / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(textwrap.dedent(text))


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    write(r, {"swarm/elements.yaml": ELEMENTS, "pkg/__init__.py": "def double(x):\n    return x * 2\n",
              "judge/rules.py": "LIMIT = 5\n", "web/page.html": "<p>hi</p>\n",
              "tests/test_pkg.py": "from pkg import double\n\n\ndef test_double():\n    assert double(2) == 4\n\n\n"
                                   "def test_double_zero():\n    assert double(0) == 0\n"})
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    return r


def item_for(files, element="platform", environment="unit", source=ACC):
    return {"_id": "W-test0001", "element": element, "files": sorted(files),
            "acceptance": {"test": ACC_PATH, "environment": environment, "source": source,
                           "hash": queue.test_hash(source)}}


def branch(repo, files, delete=()):
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "item")
    write(repo, files)
    for d in delete:
        (repo / d).unlink()
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "work")
    git(repo, "checkout", "-q", "main")
    return base


def run(repo, item, base, **kw):
    return checks.run(item, repo=repo, base=base, branch="item", log_dir=repo.parent / "logs", **kw)


GOOD = {"pkg/triple.py": "def triple(x):\n    return x * 3\n"}


def test_work_that_meets_its_test_passes_and_leaves_no_worktree_behind(repo):
    base = branch(repo, GOOD)
    res = run(repo, item_for(["pkg/triple.py"]), base)
    assert res["verdict"] == "pass" and res["scorecard"] == "not yet measured", checks.render(res)
    assert res["stages"]["acceptance"]["tests"] == 1 and res["stages"]["suite"]["tests"] == 3   # two existing + the acceptance test
    assert checks.render(res).splitlines()[0].startswith("PASS")
    assert git(repo, "worktree", "list").count("\n") == 0 and git(repo, "status", "--short") == ""


def test_missing_feature_fails_at_the_acceptance_test(repo):
    base = branch(repo, {"pkg/other.py": "X = 1\n"})
    res = run(repo, item_for(["pkg/other.py"]), base)
    assert res["verdict"] == "fail" and res["stage"] == "acceptance"
    assert "suite" not in res["stages"], "the cascade must stop at the first failure"


def test_a_file_the_item_may_not_change_fails_scope(repo):
    base = branch(repo, {**GOOD, "web/page.html": "<p>changed</p>\n"})
    res = run(repo, item_for(["pkg/triple.py"]), base)
    assert res["verdict"] == "fail" and res["stage"] == "scope"
    assert any("web/page.html" in reason for _, reason in res["errors"])


def test_a_build_that_edits_its_own_acceptance_test_or_another_test_fails_scope(repo):
    base = branch(repo, {**GOOD, ACC_PATH: "def test_triple():\n    assert True\n"})
    res = run(repo, item_for(["pkg/triple.py"]), base)
    assert res["verdict"] == "fail" and res["stage"] == "scope"
    assert any("its own acceptance test" in reason for _, reason in res["errors"])
    git(repo, "branch", "-D", "item")
    base = branch(repo, {**GOOD, "tests/test_pkg.py": "def test_double():\n    assert True\n"})
    res = run(repo, item_for(["pkg/triple.py"]), base)
    assert res["verdict"] == "fail" and res["stage"] == "scope"


def test_even_a_listed_acceptance_test_cannot_be_edited_by_the_build(repo):
    base = branch(repo, {**GOOD, ACC_PATH: "def test_triple():\n    assert True\n"})
    res = run(repo, item_for(["pkg/triple.py", ACC_PATH]), base)
    assert res["verdict"] == "fail" and res["stage"] == "scope"


def test_a_file_owned_by_evaluation_is_out_of_scope_for_other_elements(repo):
    base = branch(repo, {**GOOD, "judge/rules.py": "LIMIT = 500\n"})
    res = run(repo, item_for(["pkg/triple.py", "judge/rules.py"]), base)
    assert res["verdict"] == "fail" and res["stage"] == "scope"
    assert any("owned by evaluation" in reason for _, reason in res["errors"])
    res = run(repo, item_for(["pkg/triple.py", "judge/rules.py"], element="evaluation"), base)
    assert res["verdict"] == "pass", checks.render(res)


def test_a_branch_cannot_hand_itself_a_file_by_editing_the_element_map(repo):
    stolen = ELEMENTS.replace("'judge/**', ", "").replace("'pkg/**'", "'pkg/**', 'judge/**'")
    base = branch(repo, {**GOOD, "swarm/elements.yaml": stolen, "judge/rules.py": "LIMIT = 500\n"})
    res = run(repo, item_for(["pkg/triple.py", "swarm/elements.yaml", "judge/rules.py"]), base)
    assert res["verdict"] == "fail" and res["stage"] == "scope"


def test_a_frozen_test_that_no_longer_matches_its_hash_fails_scope(repo):
    base = branch(repo, GOOD)
    item = item_for(["pkg/triple.py"])
    item["acceptance"]["source"] = "def test_triple():\n    assert True\n"
    res = run(repo, item, base)
    assert res["verdict"] == "fail" and res["stage"] == "scope"


def test_the_trusted_copy_takes_only_permitted_files_from_the_branch(repo):
    base = branch(repo, {**GOOD, "tests/test_pkg.py": "def test_double():\n    assert True\n"}, delete=["web/page.html"])
    item = item_for(["pkg/triple.py"])
    tree = checks.build_tree(repo, base, "item", item, checks.changed_files(repo, base, "item"))
    try:
        assert (tree / "pkg/triple.py").exists() and (tree / "web/page.html").exists()
        assert "double(2) == 4" in (tree / "tests/test_pkg.py").read_text()
        assert (tree / ACC_PATH).read_text() == ACC
    finally:
        checks.drop_tree(repo, tree)


def test_breaking_existing_behaviour_fails_at_the_elements_own_tests(repo):
    base = branch(repo, {**GOOD, "pkg/__init__.py": "def double(x):\n    return x * 3\n"})
    res = run(repo, item_for(["pkg/triple.py", "pkg/__init__.py"]), base)
    assert res["verdict"] == "fail" and res["stage"] == "element"
    assert res["errors"][0][0].endswith("::test_double")


def test_an_environment_that_is_not_here_is_a_fault_and_never_a_pass(repo):
    base = branch(repo, GOOD)
    res = run(repo, item_for(["pkg/triple.py"], environment="mac"), base)
    assert res["verdict"] == "fault" and res["unavailable"] == ["acceptance:mac"]
    assert res["stages"]["suite"]["failed"] == 0, "the stages that can run here still run"
    assert checks.render(res).splitlines()[0].startswith("FAULT")
    res = run(repo, item_for(["pkg/triple.py"], environment="mac"), base, capabilities=("unit", "mac"))
    assert res["verdict"] == "pass"


def test_a_harness_timeout_is_a_fault_not_a_failure(repo):
    slow = "import time\n\n\ndef test_triple():\n    time.sleep(30)\n"
    base = branch(repo, GOOD)
    res = run(repo, item_for(["pkg/triple.py"], source=slow), base, timeout=2)
    assert res["verdict"] == "fault" and "did not finish" in res["errors"][0][1]


def test_a_missing_branch_is_a_fault(repo):
    res = checks.run(item_for(["pkg/triple.py"]), repo=repo, base="HEAD", branch="nope", log_dir=repo.parent / "logs")
    assert res["verdict"] == "fault"


def test_an_acceptance_test_that_collects_nothing_fails(repo):
    base = branch(repo, GOOD)
    res = run(repo, item_for(["pkg/triple.py"], source="X = 1\n"), base)
    assert res["verdict"] == "fail" and res["stage"] == "acceptance"


def test_output_is_at_most_fifteen_lines_and_ends_with_a_log_that_exists(repo):
    many = "import pytest\n\n\n@pytest.mark.parametrize('n', range(40))\ndef test_triple(n):\n    assert n < 0, 'x' * 500\n"
    base = branch(repo, GOOD)
    res = run(repo, item_for(["pkg/triple.py"], source=many), base)
    lines = checks.render(res).splitlines()
    assert len(lines) <= checks.MAX_LINES and lines[0].startswith("FAIL at acceptance: 40 failed")
    assert all(line.startswith("ERROR ") for line in lines[1:-2]) and "more; see the log" in lines[-3]
    assert max(len(line) for line in lines) < 400
    from pathlib import Path
    assert lines[-1].startswith("log: ") and Path(lines[-1][5:]).exists()


def test_fast_mode_runs_the_same_seeded_sample_every_time(repo):
    cases = "import pytest\n\n\n@pytest.mark.parametrize('n', range(50))\ndef test_n(n):\n    assert n >= 0\n"
    write(repo, {"tests/test_many.py": cases})
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "more tests")
    base = branch(repo, GOOD)
    a = run(repo, item_for(["pkg/triple.py"]), base, fast=True)
    b = run(repo, item_for(["pkg/triple.py"]), base, fast=True)
    assert a["verdict"] == b["verdict"] == "pass", checks.render(a)
    assert a["stages"]["suite"]["tests"] == b["stages"]["suite"]["tests"] == checks.FAST_SAMPLE
    log = repo.parent / "logs" / "x.log"
    assert checks.fast_sample(repo, ["tests"], log, 60) == checks.fast_sample(repo, ["tests"], log, 60)
    assert "(fast sample)" in checks.render(a).splitlines()[0]
