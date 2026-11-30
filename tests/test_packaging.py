"""The packaged plugin: the user's things live in GF_HOME apart from the code, crews run on the person's Claude plan,
a release is the code at a commit and builds the same every time, and the launcher keeps its folders where it says."""
import hashlib
import importlib
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from forge import paths, runner

ROOT = Path(__file__).resolve().parent.parent
LAUNCH = ROOT / "plugin" / "gadgetforge" / "bin" / "launch"


def test_a_checkout_keeps_everything_where_it_always_was(monkeypatch):
    monkeypatch.delenv("GF_HOME", raising=False)
    monkeypatch.delenv("IDEAS_REPO", raising=False)
    assert paths.home() == paths.CODE
    assert paths.data() == paths.CODE / "data"
    assert paths.ideas_repo() == (paths.CODE / "ideas-repo").resolve()


def test_an_installed_copy_keeps_the_users_things_in_gf_home(monkeypatch, tmp_path):
    monkeypatch.setenv("GF_HOME", str(tmp_path))
    monkeypatch.delenv("IDEAS_REPO", raising=False)
    assert paths.data() == tmp_path / "data"
    assert paths.env_file() == tmp_path / ".env"
    assert paths.mongodb() == tmp_path / ".mongodb"
    assert paths.ideas_repo() == (tmp_path / "ideas-repo").resolve()
    from forge import gitops
    assert gitops.repo() == (tmp_path / "ideas-repo").resolve()


def test_the_version_is_dev_in_a_checkout():
    assert paths.version() == ("dev" if not (paths.CODE / "VERSION").exists() else (paths.CODE / "VERSION").read_text().strip())


def test_crews_never_run_on_an_api_key_or_a_cloud_provider(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX"):
        monkeypatch.setenv(k, "x")
    monkeypatch.setenv("HOME_THING", "kept")
    env = runner.clean_env()
    assert not {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX"} & set(env)
    assert env["HOME_THING"] == "kept"


def test_the_crews_server_is_this_same_install(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "RUNS", tmp_path)
    monkeypatch.setenv("GF_HOME", str(tmp_path / "home"))
    cfg = json.loads(runner.mcp_config("r9", "nikhil").read_text())["mcpServers"]["gadgetforge"]
    assert cfg["command"] == sys.executable and cfg["args"] == ["-m", "gadgetforge.mcp_server"]
    assert cfg["env"]["GF_HOME"] == str(tmp_path / "home") and cfg["env"]["PYTHONPATH"] == str(runner.ROOT)


def test_claude_bin_prefers_the_one_named(monkeypatch, tmp_path):
    fake = tmp_path / "claude"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    monkeypatch.setenv("CLAUDE_BIN", str(fake))
    assert runner.claude_bin() == str(fake)


# ---- releases

@pytest.fixture(scope="module")
def built(tmp_path_factory):
    sys.path.insert(0, str(ROOT / "scripts"))
    br = importlib.import_module("build_release")
    out = tmp_path_factory.mktemp("dist")
    a = br.build("2026.11.30.7", out=out / "a", lock_bytes=b"pinned==1.0\n")
    b = br.build("2026.11.30.7", out=out / "b", lock_bytes=b"pinned==1.0\n")
    return br, a, b, out


def test_a_release_builds_the_same_bytes_every_time(built):
    _br, a, b, out = built
    assert a["sha256"] == b["sha256"]
    data = (out / "a" / a["file"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == a["sha256"] and len(data) == a["size"]


def test_a_release_is_what_runs_and_says_which_version_it_is(built):
    _br, a, _b, out = built
    with tarfile.open(out / "a" / a["file"]) as t:
        names = set(t.getnames())
        assert t.extractfile("VERSION").read().decode().strip() == "2026.11.30.7"
        assert t.extractfile("COMMIT").read().decode().strip() == a["commit"]
        assert t.extractfile("requirements.lock").read() == b"pinned==1.0\n"
    assert {"gadgetforge/mcp_server.py", "api/app.py", "plugin/gadgetforge/bin/launch", "forge/paths.py"} <= names
    assert not any(n.startswith(("tests/", "community/", "docs/", "demo/", ".github/")) for n in names)


def test_a_release_version_is_a_date_and_a_build_number(built):
    br = built[0]
    with pytest.raises(SystemExit):
        br.build("1.2.3", lock_bytes=b"")
    assert br.default_version(0).startswith("1970.1.1.")


# ---- the launcher

def launch(*args, home, extra=None):
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "GF_HOME": str(home / "gf"), "GF_PACKAGED": "1",
           "GF_SITE": "http://127.0.0.1:9", **(extra or {})}
    return subprocess.run(["bash", str(LAUNCH), *args], capture_output=True, text=True, env=env, timeout=60)


def test_the_launcher_says_where_things_are_without_touching_the_network(tmp_path):
    r = launch("where", home=tmp_path)
    assert r.returncode == 0, r.stderr
    assert f"home:     {tmp_path / 'gf'}" in r.stdout and "version:  none" in r.stdout
    assert (tmp_path / "gf" / "data").is_dir() and (tmp_path / "gf" / "versions").is_dir()


def test_with_no_site_and_nothing_installed_the_launcher_says_so_plainly(tmp_path):
    r = launch("prepare", home=tmp_path)
    assert r.returncode != 0
    assert "Could not reach http://127.0.0.1:9" in r.stderr and "nothing is installed yet" in r.stderr
    assert not any((tmp_path / "gf" / "versions").glob("2*"))


def test_offline_the_launcher_starts_the_last_version_that_installed(tmp_path):
    gf = tmp_path / "gf"
    (gf / "versions" / "2026.11.30.7").mkdir(parents=True)
    (gf / "versions" / "2026.11.30.7" / ".ready").touch()
    (gf / "current").write_text("2026.11.30.7 " + "a" * 64 + " https://gadgetforge.app/dl/x\n")
    r = launch("prepare", home=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "using the version installed last" in r.stderr


def test_the_launcher_passes_shellcheck():
    sc = subprocess.run(["which", "shellcheck"], capture_output=True, text=True).stdout.strip()
    if not sc:
        pytest.skip("shellcheck not installed")
    r = subprocess.run([sc, "-S", "warning", str(LAUNCH)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


# ---- one viewer per computer, from the newest version

def test_a_viewer_never_steps_aside_while_a_crew_works(monkeypatch):
    from fastapi.testclient import TestClient
    from api import app as api_app
    busy = runner.Runner(lambda: None)
    busy.active[busy.key("demo", "lamp")] = {"proc": None, "runId": "r1"}
    monkeypatch.setattr(api_app, "RUNNER", busy)
    c = TestClient(api_app.app)
    assert c.get("/app/version").json()["busy"] is True
    assert c.post("/app/quit").json() == {"quitting": False, "reason": "a crew is working"}
