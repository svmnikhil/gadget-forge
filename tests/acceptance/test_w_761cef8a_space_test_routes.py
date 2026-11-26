"""Acceptance for W-761cef8a: the routes that let the bench page run the live Space test.

No network, no real token, no page. run_live is replaced by a stand-in and the secrets store is pointed
at a temporary file. Every test loads its own fresh copy of api/app.py, so no run is left over.

The interface this test fixes, all of it in api/app.py:

  space_test_script()      returns the loaded scripts/m2a_space_test.py module. The start route calls
                           space_test_script().run_live(render=SPACE_TEST_RENDER, out=SPACE_TEST_OUT),
                           looking all three up when the route is called, in a background thread of
                           the server process.
  SPACE_TEST_RENDER        <repo>/swarm/plan/reference/massing.png
  SPACE_TEST_OUT           <repo>/data/m2a

  POST /space-test/run     starts a run and answers 200 {"state": "running"} at once.
                           409 when no Hugging Face token is set in swarm/secrets.py: the text names the
                           "Hugging Face token" and the "bench page"; run_live is not called.
                           409 when a run is already going: the text says "already".
  GET /space-test          {"state": "never_run" | "running" | "finished" | "failed",
                            "error": the error's type name when failed, else None,
                            "rows": the rows of results.json when finished, else [],
                            "spaces": when finished, one per Space in the order first seen in the rows:
                               {"space", "mean_proportion_error_pct", "mean_outline_overlap"  (over the rows
                                with ok true; None when there are none),
                                "mean_seconds"  (over the rows whose call worked; None when there are none),
                                "calls_ok", "calls"}; else []}
                           Anything run_live raises, SystemExit included, makes the state "failed".
  GET /space-test/contact_sheet.png   the file SPACE_TEST_OUT/contact_sheet.png as image/png; 404 without it.

Nothing returned, printed or logged holds the token or an error's message.
"""
import importlib.util
import itertools
import json
import sys
import threading
import time
from pathlib import Path

import mongomock
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "hf_MadeUpForTheSpaceTestRoutes0123456789"
_COUNT = itertools.count()

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

A, B, C = "one/Space-A", "two/Space-B", "three/Space-C"


def _row(space, seed, ok, err, iou, seconds, call_ok, call_error=None):
    row = {"space": space, "seed": seed, "file": f"/nowhere/{seed}.png", "ok": ok, "proportion_error_pct": err,
           "outline_overlap": iou, "sent": {"space": space, "seed": seed}, "seconds": seconds,
           "call_ok": call_ok, "call_error": call_error}
    if not ok:
        row["error"] = f"call failed: {call_error}" if not call_ok else "no object found in the picture"
    return row


ROWS = [
    _row(A, 7, True, 4.0, 0.8, 10.0, True),
    _row(A, 11, True, 8.0, 0.6, 20.0, True),
    _row(A, 23, False, None, None, 3.0, False, "CallBroke"),
    _row(B, 7, False, None, None, 6.0, True),
    _row(B, 11, False, None, None, 1.0, False, "CallBroke"),
    _row(B, 23, False, None, None, 1.0, False, "CallBroke"),
    _row(C, 7, False, None, None, 0.5, False, "SpaceDown"),
    _row(C, 11, False, None, None, 0.5, False, "SpaceDown"),
    _row(C, 23, False, None, None, 0.5, False, "SpaceDown"),
]


class StandIn:
    """Stands in for the script module: run_live records its call, can wait, can fail, else writes the report."""

    def __init__(self, hold=False, error=None):
        self.hold, self.error = hold, error
        self.calls = []
        self.started, self.release = threading.Event(), threading.Event()

    def run_live(self, render=None, out=None):
        self.calls.append((render, out))
        self.started.set()
        if self.hold:
            self.release.wait(10)
        if self.error is not None:
            raise self.error
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "results.json").write_text(json.dumps({"render": str(render), "reference_h_over_w": 1.2, "rows": ROWS}))
        Image.new("RGB", (8, 8), "white").save(out / "contact_sheet.png")


class Recording:
    """A test client that keeps every response, so all of them can be searched for the token."""

    def __init__(self, client):
        self.client, self.seen = client, []

    def _keep(self, r):
        self.seen.append(r.content + repr(dict(r.headers)).encode())
        return r

    def get(self, *a, **k):
        return self._keep(self.client.get(*a, **k))

    def post(self, *a, **k):
        return self._keep(self.client.post(*a, **k))


def fresh_app(monkeypatch):
    monkeypatch.setenv("MONGODB_URI", "mongomock://x")
    name = f"api_app_space_test_{next(_COUNT)}"
    spec = importlib.util.spec_from_file_location(name, ROOT / "api" / "app.py")
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, mod)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "_db", mongomock.MongoClient().forge)
    return mod


@pytest.fixture
def bench(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import swarm.secrets as secrets
    store = tmp_path / "store" / ".env"
    store.parent.mkdir()
    monkeypatch.setattr(secrets, "DEFAULT_PATH", store)
    api_app = fresh_app(monkeypatch)

    class Bench:
        pass
    b = Bench()
    b.app, b.secrets, b.store = api_app, secrets, store
    b.default_render, b.default_out = api_app.SPACE_TEST_RENDER, api_app.SPACE_TEST_OUT
    b.render, b.out = tmp_path / "massing.png", tmp_path / "m2a"
    Image.new("RGB", (8, 8), "grey").save(b.render)
    monkeypatch.setattr(api_app, "SPACE_TEST_RENDER", b.render)
    monkeypatch.setattr(api_app, "SPACE_TEST_OUT", b.out)
    b.real_script = api_app.space_test_script

    def stand_in(**kw):
        s = StandIn(**kw)
        monkeypatch.setattr(api_app, "space_test_script", lambda: s)
        return s
    b.stand_in = stand_in
    b.c = Recording(TestClient(api_app.app))
    return b


def settled(c, seconds=10):
    """The state once it is no longer running."""
    end = time.monotonic() + seconds
    while True:
        r = c.get("/space-test")
        assert r.status_code == 200
        got = r.json()
        if got["state"] != "running":
            return got
        assert time.monotonic() < end, "the run never stopped being 'running'"
        time.sleep(0.02)


def no_token(b, capfd, caplog):
    out, err = capfd.readouterr()
    assert TOKEN not in out, "the token was printed to stdout"
    assert TOKEN not in err, "the token was printed to stderr"
    assert TOKEN not in caplog.text, "the token was logged"
    for body in b.c.seen:
        assert TOKEN.encode() not in body, "a response held the token"


def test_the_script_and_the_paths_are_the_real_ones(bench):
    assert Path(bench.default_render).resolve() == (ROOT / "swarm" / "plan" / "reference" / "massing.png").resolve()
    assert Path(bench.default_out).resolve() == (ROOT / "data" / "m2a").resolve()
    mod = bench.real_script()
    assert Path(mod.__file__).resolve() == (ROOT / "scripts" / "m2a_space_test.py").resolve()
    assert callable(mod.run_live)


def test_never_run_says_so_and_has_no_contact_sheet(bench):
    bench.stand_in()
    got = bench.c.get("/space-test")
    assert got.status_code == 200
    got = got.json()
    assert got["state"] == "never_run"
    assert got["error"] is None and got["rows"] == [] and got["spaces"] == []
    assert bench.c.get("/space-test/contact_sheet.png").status_code == 404


def test_no_token_is_refused_plainly_and_nothing_runs(bench, capfd, caplog):
    s = bench.stand_in()
    assert bench.secrets.get() is None
    r = bench.c.post("/space-test/run")
    assert r.status_code == 409
    said = r.text.lower()
    assert "hugging face token" in said and "bench page" in said
    time.sleep(0.2)
    assert s.calls == [], "run_live must not be called without a token"
    assert bench.c.get("/space-test").json()["state"] == "never_run"
    no_token(bench, capfd, caplog)


def test_a_run_goes_on_in_the_background_refuses_a_second_and_finishes_with_the_numbers(bench, capfd, caplog):
    bench.secrets.save(TOKEN, path=bench.store)
    s = bench.stand_in(hold=True)
    try:
        r = bench.c.post("/space-test/run")
        assert r.status_code == 200 and r.json()["state"] == "running"
        assert s.started.wait(5), "run_live was never called"
        assert not s.release.is_set()
        now = bench.c.get("/space-test").json()
        assert now["state"] == "running", "the start route must answer while the run is still going"
        assert now["rows"] == [] and now["spaces"] == [] and now["error"] is None

        again = bench.c.post("/space-test/run")
        assert again.status_code == 409 and "already" in again.text.lower()
        assert len(s.calls) == 1, "a second run was started while the first was going"
    finally:
        s.release.set()

    got = settled(bench.c)
    assert got["state"] == "finished" and got["error"] is None
    render, out = s.calls[0]
    assert Path(render) == bench.render and Path(out) == bench.out
    assert got["rows"] == ROWS

    assert [x["space"] for x in got["spaces"]] == [A, B, C]
    a, b_, c_ = got["spaces"]
    assert a["mean_proportion_error_pct"] == pytest.approx(6.0, abs=0.01)
    assert a["mean_outline_overlap"] == pytest.approx(0.7, abs=0.001)
    assert a["mean_seconds"] == pytest.approx(15.0, abs=0.01)
    assert (a["calls_ok"], a["calls"]) == (2, 3)
    assert b_["mean_proportion_error_pct"] is None and b_["mean_outline_overlap"] is None
    assert b_["mean_seconds"] == pytest.approx(6.0, abs=0.01)
    assert (b_["calls_ok"], b_["calls"]) == (1, 3)
    assert c_["mean_proportion_error_pct"] is None and c_["mean_outline_overlap"] is None
    assert c_["mean_seconds"] is None
    assert (c_["calls_ok"], c_["calls"]) == (0, 3)

    sheet = bench.c.get("/space-test/contact_sheet.png")
    assert sheet.status_code == 200
    assert sheet.headers["content-type"].startswith("image/png")
    assert sheet.content == (bench.out / "contact_sheet.png").read_bytes()

    # a finished run does not stand in the way of the next one
    s.hold = False
    assert bench.c.post("/space-test/run").status_code == 200
    assert settled(bench.c)["state"] == "finished"
    assert len(s.calls) == 2
    no_token(bench, capfd, caplog)


def test_a_failed_run_is_reported_by_its_type_alone(bench, capfd, caplog):
    bench.secrets.save(TOKEN, path=bench.store)

    class SpaceBroke(Exception):
        pass

    s = bench.stand_in(error=SpaceBroke(f"401 unauthorised for Bearer {TOKEN} extra-words-of-the-message"))
    assert bench.c.post("/space-test/run").status_code == 200
    got = settled(bench.c)
    assert len(s.calls) == 1
    assert got["state"] == "failed"
    assert got["error"] == "SpaceBroke"
    assert got["rows"] == [] and got["spaces"] == []
    out, err = capfd.readouterr()
    said = out + err + caplog.text + b"".join(bench.c.seen).decode("utf-8", "replace")
    assert TOKEN not in said, "the token got out through the error"
    assert "extra-words-of-the-message" not in said, "an error's message must never be repeated, only its type"

    # a failed run can be tried again
    s.error = None
    assert bench.c.post("/space-test/run").status_code == 200
    assert settled(bench.c)["state"] == "finished"


def test_a_run_that_exits_is_failed_not_running_for_ever(bench, capfd, caplog):
    bench.secrets.save(TOKEN, path=bench.store)
    bench.stand_in(error=SystemExit("A Hugging Face token is needed to call the Spaces."))
    assert bench.c.post("/space-test/run").status_code == 200
    got = settled(bench.c)
    assert got["state"] == "failed" and got["error"] == "SystemExit"
    no_token(bench, capfd, caplog)
