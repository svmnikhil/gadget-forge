"""Acceptance for W-47a1d96c: every live Space test run leaves a record on disk, and a restarted viewer reads it.

No network, no real token. run_live is replaced by a stand-in, as in the kept W-761cef8a test. A 'restart'
is a second fresh copy of api/app.py pointed at the same output folder.

The interface this test fixes, all of it in api/app.py:

  SPACE_TEST_OUT / "last_run.json"   written when a background run ends, whether it finished or failed, with
                           SPACE_TEST_OUT looked up when the run ends and the folder made if it is missing
                           (a run that fails early never makes it):
                           {"state": "finished" | "failed",
                            "error": the error's type name when failed, else null (never its text),
                            "at": ISO 8601 time}
                           Each run replaces the record of the one before.
  GET /space-test          while this process has had no run of its own (its state would be "never_run"),
                           reads the record: "failed" gives {"state": "failed", "error": <type>, "rows": [],
                           "spaces": []}; "finished" gives the rows of SPACE_TEST_OUT/results.json and their
                           per-Space means, as after a run in memory. No record, or one that cannot be read,
                           is "never_run" with status 200. A run of this process always wins over the record.
"""
import datetime
import importlib.util
import itertools
import json
import sys
import threading
import time
from pathlib import Path

import mongomock
import pytest

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "hf_MadeUpForTheLastRunRecord0123456789"
WORDS = "extra-words-of-the-message"
_COUNT = itertools.count()

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ROWS = [
    {"space": "one/Space-A", "seed": 7, "file": "/nowhere/7.png", "ok": True, "proportion_error_pct": 4.0,
     "outline_overlap": 0.8, "sent": {"seed": 7}, "seconds": 10.0, "call_ok": True, "call_error": None},
    {"space": "one/Space-A", "seed": 11, "file": "/nowhere/11.png", "ok": False, "proportion_error_pct": None,
     "outline_overlap": None, "sent": {"seed": 11}, "seconds": 2.0, "call_ok": False, "call_error": "CallBroke",
     "error": "call failed: CallBroke"},
]


class SpaceBroke(Exception):
    pass


class StandIn:
    """Stands in for the script module: run_live can wait, can fail before making the folder, else writes the report."""

    def __init__(self, hold=False, error=None):
        self.hold, self.error = hold, error
        self.started, self.release = threading.Event(), threading.Event()

    def run_live(self, render=None, out=None):
        self.started.set()
        if self.hold:
            self.release.wait(10)
        if self.error is not None:
            raise self.error
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "results.json").write_text(json.dumps({"render": str(render), "reference_h_over_w": 1.2, "rows": ROWS}))


@pytest.fixture
def viewer(tmp_path, monkeypatch):
    """viewer(**stand_in_args) -> (client, stand_in, out): a fresh copy of the app each call, like a restart."""
    from fastapi.testclient import TestClient

    import swarm.secrets as secrets
    store = tmp_path / "store" / ".env"
    store.parent.mkdir()
    monkeypatch.setattr(secrets, "DEFAULT_PATH", store)
    secrets.save(TOKEN, path=store)
    monkeypatch.setenv("MONGODB_URI", "mongomock://x")
    out = tmp_path / "m2a"

    def start(**kw):
        name = f"api_app_last_run_{next(_COUNT)}"
        spec = importlib.util.spec_from_file_location(name, ROOT / "api" / "app.py")
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, mod)
        spec.loader.exec_module(mod)
        monkeypatch.setattr(mod, "_db", mongomock.MongoClient().forge)
        monkeypatch.setattr(mod, "SPACE_TEST_RENDER", tmp_path / "massing.png")
        monkeypatch.setattr(mod, "SPACE_TEST_OUT", out)
        s = StandIn(**kw)
        monkeypatch.setattr(mod, "space_test_script", lambda: s)
        return TestClient(mod.app), s, out
    return start


def run(c, seconds=10):
    """Start a run and give the state once it is no longer running."""
    assert c.post("/space-test/run").status_code == 200
    end = time.monotonic() + seconds
    while True:
        got = c.get("/space-test").json()
        if got["state"] != "running":
            return got
        assert time.monotonic() < end, "the run never stopped being 'running'"
        time.sleep(0.02)


def record(out, state, seconds=5):
    """The record on disk once it says `state`; the test fails if it never does."""
    f = Path(out) / "last_run.json"
    end = time.monotonic() + seconds
    while True:
        try:
            got = json.loads(f.read_text())
            if got.get("state") == state:
                return got, f.read_text()
        except (OSError, ValueError):
            pass
        assert time.monotonic() < end, f"no last_run.json saying {state!r} was written beside the results"
        time.sleep(0.02)


def is_a_time(text):
    assert isinstance(text, str) and text
    datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def test_a_failed_run_leaves_a_record_with_the_type_alone_and_a_restart_reads_it(viewer):
    c, _, out = viewer(error=SpaceBroke(f"401 unauthorised for Bearer {TOKEN} {WORDS}"))
    assert not out.exists(), "the stand-in fails before the folder is made, as the real script can"
    assert run(c)["state"] == "failed"
    got, text = record(out, "failed")
    assert got["error"] == "SpaceBroke"
    is_a_time(got["at"])
    assert TOKEN not in text and WORDS not in text, "the record must hold the error's type, never its text"

    again, _, _ = viewer()
    r = again.get("/space-test")
    assert r.status_code == 200
    assert TOKEN not in r.text and WORDS not in r.text
    seen = r.json()
    assert seen["state"] == "failed" and seen["error"] == "SpaceBroke"
    assert seen["rows"] == [] and seen["spaces"] == []


def test_a_run_that_exits_leaves_a_failed_record_too(viewer):
    c, _, out = viewer(error=SystemExit("A Hugging Face token is needed to call the Spaces."))
    assert run(c)["state"] == "failed"
    got, _ = record(out, "failed")
    assert got["error"] == "SystemExit"


def test_a_finished_run_leaves_a_record_and_a_restart_shows_its_results(viewer):
    c, _, out = viewer()
    first = run(c)
    assert first["state"] == "finished" and first["rows"] == ROWS
    got, _ = record(out, "finished")
    assert got["error"] is None
    is_a_time(got["at"])

    again, _, _ = viewer()
    seen = again.get("/space-test").json()
    assert seen["state"] == "finished" and seen["error"] is None
    assert seen["rows"] == ROWS
    assert seen["spaces"] == first["spaces"] and len(seen["spaces"]) == 1


def test_a_later_failure_replaces_the_record_of_an_earlier_finish(viewer):
    c, s, out = viewer()
    assert run(c)["state"] == "finished"
    record(out, "finished")
    s.error = SpaceBroke(WORDS)
    assert run(c)["state"] == "failed"
    record(out, "failed")

    again, _, _ = viewer()
    seen = again.get("/space-test").json()
    assert seen["state"] == "failed" and seen["error"] == "SpaceBroke"
    assert seen["rows"] == [] and seen["spaces"] == [], "old results must not be shown as the last run's"


def test_a_run_of_this_process_wins_over_the_record(viewer):
    c, _, out = viewer(error=SpaceBroke(WORDS))
    assert run(c)["state"] == "failed"
    record(out, "failed")

    again, s, _ = viewer(hold=True)
    try:
        assert again.get("/space-test").json()["state"] == "failed"
        assert again.post("/space-test/run").status_code == 200
        assert s.started.wait(5)
        now = again.get("/space-test").json()
        assert now["state"] == "running" and now["error"] is None
    finally:
        s.release.set()
    record(out, "finished")


def test_no_record_or_one_that_cannot_be_read_is_never_run(viewer):
    c, _, out = viewer()
    assert c.get("/space-test").json()["state"] == "never_run"
    out.mkdir(parents=True)
    for bad in ("{not json", "[1, 2]", json.dumps({"state": "finished", "error": None, "at": "2026-11-26T10:00:00"})):
        (out / "last_run.json").write_text(bad)     # the last one: finished, but no results.json beside it
        r = c.get("/space-test")
        assert r.status_code == 200, f"a record of {bad!r} must not break the route"
        got = r.json()
        assert got["state"] == "never_run" and got["rows"] == [] and got["spaces"] == []
