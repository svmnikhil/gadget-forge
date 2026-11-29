"""The viewer updates itself: fast-forward only, nothing lost, and back where it was if the new code does not load."""
import subprocess

import pytest

from gadgetforge import update as upd


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture()
def repos(tmp_path):
    origin, work, other = tmp_path / "origin.git", tmp_path / "work", tmp_path / "other"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(other)], check=True, capture_output=True)
    (other / "app.py").write_text("v1\n"); (other / "requirements.txt").write_text("a\n")
    git(other, "checkout", "-q", "-b", "main"); git(other, "add", "-A"); git(other, "commit", "-q", "-m", "one"); git(other, "push", "-q", "origin", "main")
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True, capture_output=True)
    return work, other


def push(other, text="v2\n", reqs=None, branch="main"):
    (other / "app.py").write_text(text)
    if reqs:
        (other / "requirements.txt").write_text(reqs)
    git(other, "add", "-A"); git(other, "commit", "-q", "-m", "two"); git(other, "push", "-q", "origin", f"HEAD:{branch}")


def test_nothing_new_means_no_restart(repos):
    work, _ = repos
    r = upd.update(root=work, check=lambda root: None)
    assert r == {"updated": False, "from": r["from"], "to": r["from"], "branch": "main", "restart": False}


def test_it_fast_forwards_and_asks_for_a_restart(repos):
    work, other = repos
    push(other)
    installed = []
    r = upd.update(root=work, check=lambda root: None, deps=lambda root: installed.append(1))
    assert r["updated"] and r["restart"] and r["from"] != r["to"] and (work / "app.py").read_text() == "v2\n"
    assert installed == []                                             # requirements did not change
    assert upd.status(work)["commit"] == r["to"] and upd.status(work)["uncommitted"] == []


def test_new_requirements_are_installed_before_the_code_is_checked(repos):
    work, other = repos
    push(other, reqs="a\nb\n")
    order = []
    upd.update(root=work, check=lambda root: order.append("check"), deps=lambda root: order.append("install"))
    assert order == ["install", "check"]


def test_code_that_does_not_load_is_put_back_and_the_viewer_stays_up(repos):
    work, other = repos
    before = upd.status(work)["commit"]
    push(other, "broken\n")
    with pytest.raises(upd.UpdateRefused, match="does not load"):
        upd.update(root=work, check=lambda root: "SyntaxError: nope")
    assert upd.status(work)["commit"] == before and (work / "app.py").read_text() == "v1\n"


def test_uncommitted_work_and_a_running_session_both_refuse(repos):
    work, other = repos
    push(other)
    with pytest.raises(upd.UpdateRefused, match="session is running"):
        upd.update(root=work, busy=lambda: True, check=lambda root: None)
    (work / "app.py").write_text("my edit\n")
    with pytest.raises(upd.UpdateRefused, match="uncommitted"):
        upd.update(root=work, check=lambda root: None)
    assert (work / "app.py").read_text() == "my edit\n"                 # nothing of the person's is touched


def test_it_can_move_to_another_branch_of_the_same_remote(repos):
    work, other = repos
    push(other, "on crew\n", branch="crew-v2")
    r = upd.update("crew-v2", root=work, check=lambda root: None)
    assert r["updated"] and upd.status(work)["branch"] == "crew-v2" and (work / "app.py").read_text() == "on crew\n"


def test_a_branch_that_does_not_load_leaves_the_checkout_on_the_old_branch(repos):
    work, other = repos
    push(other, "bad\n", branch="crew-v2")
    with pytest.raises(upd.UpdateRefused):
        upd.update("crew-v2", root=work, check=lambda root: "ImportError")
    assert upd.status(work)["branch"] == "main" and (work / "app.py").read_text() == "v1\n"


def test_the_real_probe_passes_on_this_checkout():
    assert upd.probe() is None
