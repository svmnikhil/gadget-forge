"""W-926e09fb, roadmap step 20 (the director chose: build no body): the idea page has no Cover tab.

What this fixes:

  The served idea page (/, /index.html and the /assembly.js it loads) has no Cover tab, no cover panel, no
  cover script (loadCover, covToggle, mountCoverScene), no 'Cover STL' download, and does not say "cover" or
  "tray" anywhere. The other tabs stay, and each tab button still opens its own panel.

  GET /jobs/{job_id}/cover and GET /jobs/{job_id}/cover.stl answer 404, even for a job whose branch holds a
  committed cover. No route of the app has "cover" in its path.

  tests/test_viewer_conversation.py does not depend on the mechanical stage. The platform item that follows
  takes that stage out of the method and may take the cover submission (COVER) out of tests/test_flow.py, which
  the viewer does not own. So here the file is loaded with test_flow.COVER gone and its tests are run on a
  method that has no mechanical_bench: they must pass, and no cover may be submitted to a job that has no
  mechanical stage. That the same file passes on today's method is shown by the ordinary suite.

No network, no browser: the app runs in a test client on an in-memory database and a temporary ideas repository.
"""
import importlib.util
import inspect
import json
import re
import sys
from pathlib import Path

import mongomock
import pytest
from bson import ObjectId

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
for _p in (TESTS, ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

GIT_ID = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
KEPT_TABS = ["Assembly", "Wiring", "Checks", "Power &amp; pins", "Bring-up", "Firmware", "Parts"]
PAIR = re.compile(r"""\[\s*['"](\w+)['"]\s*,\s*['"](\w+)['"]\s*\]""")


@pytest.fixture
def viewer(tmp_path, monkeypatch):
    """The viewer's app on an empty database and an empty ideas repository: (client, db, the app module)."""
    monkeypatch.setenv("MONGODB_URI", "mongomock://x")
    monkeypatch.setenv("IDEAS_REPO", str(tmp_path / "ideas-repo"))
    for k, v in GIT_ID.items():
        monkeypatch.setenv(k, v)
    from fastapi.testclient import TestClient

    from api import app as api_app
    db = mongomock.MongoClient().forge
    monkeypatch.setattr(api_app, "_db", db)
    return TestClient(api_app.app), db, api_app


def _page(client, path="/index.html"):
    r = client.get(path)
    assert r.status_code == 200, f"{path} is not served ({r.status_code})"
    return r.text


def _cover_words(text):
    """Every word in the text that says cover or tray (discover and recover are other words)."""
    return sorted({w for w in re.findall(r"[A-Za-z_]*(?:cover|tray)[A-Za-z_]*", text, re.I)
                   if not w.lower().startswith(("discover", "recover"))})


def _tab_bar(html):
    m = re.search(r'id="tabs"[^>]*>(.*?)</div>', html, re.S)
    assert m, "the idea page has lost its row of tabs"
    return m.group(1)


def test_the_idea_page_has_no_cover_tab_and_keeps_the_others(viewer):
    client, _, _ = viewer
    html = _page(client)
    assert _page(client, "/") == html
    labels = [re.sub(r"<[^>]+>", "", b).strip() for b in re.findall(r"<button\b[^>]*>(.*?)</button>", _tab_bar(html), re.S)]
    assert not [x for x in labels if "cover" in x.lower()], f"the idea page still has a Cover tab: {labels}"
    for want in KEPT_TABS:
        assert want in labels, f"the {want} tab went missing: {labels}"


def test_the_cover_panel_is_gone_and_every_tab_still_opens_its_own_panel(viewer):
    client, _, _ = viewer
    html = _page(client)
    for gone in ('id="viewcov"', 'id="cov3d"', 'id="covinfo"'):
        assert gone not in html, f"the cover panel is still on the page: {gone}"
    keys = re.findall(r"""tab\(\s*['"](\w+)['"]\s*\)""", _tab_bar(html))
    assert keys and "cov" not in keys, f"a tab button still opens the cover panel: {keys}"
    listed = re.search(r"\bTABS\s*=([^\n]*)", html)
    if listed:                                   # the page finds a tab's panel by the button's position in this list
        pairs = PAIR.findall(listed.group(1))
        assert pairs, "could not read the page's list of tabs and panels"
        assert [k for k, _ in pairs] == keys, f"tab buttons {keys} and the panels they open {pairs} are out of step"
        for _, pane in pairs:
            assert f'id="{pane}"' in html, f"the tab list names a panel that is not on the page: {pane}"


def test_the_idea_page_and_its_script_say_nothing_of_a_cover_or_a_tray(viewer):
    client, _, _ = viewer
    html, js = _page(client), _page(client, "/assembly.js")
    assert "Cover STL" not in html, "the cover download is still offered"
    for name in ("loadCover", "covToggle", "clearCov", "mountCoverScene", "/cover"):
        assert name not in html, f"the idea page still has {name}"
    assert "mountCoverScene" not in js, "assembly.js still carries the cover scene nothing uses"
    assert _cover_words(html) == [], f"the idea page still mentions: {_cover_words(html)}"
    assert _cover_words(js) == [], f"the idea page's script still mentions: {_cover_words(js)}"


def test_the_page_imports_only_what_its_script_still_exports(viewer):
    client, _, _ = viewer
    html, js = _page(client), _page(client, "/assembly.js")
    m = re.search(r"""import\s*\{([^}]*)\}\s*from\s*['"]/assembly\.js['"]""", html)
    assert m, "the idea page no longer loads its assembly script"
    names = [n.split(" as ")[0].strip() for n in m.group(1).split(",") if n.strip()]
    assert "mountAssembly" in names and "describe" in names, f"the assembly view lost its script: {names}"
    for n in names:
        assert re.search(rf"export\s+(?:async\s+)?(?:function\*?|const|let|class)\s+{re.escape(n)}\b", js), \
            f"the idea page imports {n}, which assembly.js does not export: the whole page would stop"


def _job_with_a_committed_cover(db):
    """A job whose branch holds a schematic and a cover, written the way the mechanical gate wrote them."""
    from forge import gitops
    gitops.ensure_repo()
    branch = "desk-light/one"
    gitops.git("checkout", "-q", "-b", branch, "main")
    d = gitops.design_dir("demo", "desk-light")
    (d / "phase-5").mkdir(parents=True)
    (d / "phase-6").mkdir()
    (d / "phase-5" / "schematic.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (d / "phase-6" / "cover.json").write_text(json.dumps({
        "route": "standard", "size_mm": [100, 70, 30], "volume_cm3": 21.5, "tallest": "SW1", "clearance_mm": 3.0,
        "trayPieceId": "tray-bb-400", "apertures": [], "usb_slot": True}))
    (d / "phase-6" / "cover.stl").write_text("solid cover\nendsolid cover\n")
    (d / "phase-6" / "print.md").write_text("Print it flat.\n")
    gitops.commit("desk-light: a committed cover")
    gitops.git("checkout", "-q", "main")
    return str(db.jobs.insert_one({"createdBy": "demo", "ideaSlug": "desk-light", "prompt": "a desk light",
                                   "branch": branch, "status": "done", "gates": []}).inserted_id)


def test_the_two_cover_routes_answer_404_even_for_a_job_with_a_committed_cover(viewer):
    client, db, api_app = viewer
    left = [p for p in (getattr(r, "path", "") for r in api_app.app.routes) if "cover" in p.lower()]
    assert not left, f"the app still has cover routes: {left}"
    job = _job_with_a_committed_cover(db)
    assert client.get(f"/jobs/{job}/schematic.svg").status_code == 200, "the job's committed files cannot be read at all"
    for tail in ("cover", "cover.stl"):
        r = client.get(f"/jobs/{job}/{tail}")
        assert r.status_code == 404, f"GET /jobs/<job>/{tail} still answers {r.status_code}"


def test_the_conversation_tests_pass_on_a_method_with_no_mechanical_stage(tmp_path, monkeypatch):
    monkeypatch.setenv("GF_FW_OFF", "1")
    monkeypatch.delenv("KICAD_VERSION_CMD", raising=False)
    for k, v in GIT_ID.items():
        monkeypatch.setenv(k, v)
    from forge import plan, session

    real_method = plan.load_method

    def method_without_the_mechanical_stage():
        m = real_method()
        m["gates"] = [g for g in m["gates"] if g["gateId"] != "mechanical_bench"]
        return m
    monkeypatch.setattr(plan, "load_method", method_without_the_mechanical_stage)

    calls = []
    real_submit = session.submit

    def submit(db, job_id, gate_id, design, lesson=None):
        job = db.jobs.find_one({"_id": ObjectId(str(job_id))})
        r = real_submit(db, job_id, gate_id, design, lesson=lesson)
        calls.append((gate_id, [g["gateId"] for g in job["gates"]], r))
        return r
    monkeypatch.setattr(session, "submit", submit)

    import test_flow
    monkeypatch.delattr(test_flow, "COVER", raising=False)      # the platform item may take it away with the stage
    spec = importlib.util.spec_from_file_location("viewer_conversation_w926e09fb", TESTS / "test_viewer_conversation.py")
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except ImportError as e:
        pytest.fail(f"tests/test_viewer_conversation.py cannot load once test_flow has no cover to offer: {e}")

    runnable = []
    for name, fn in vars(mod).items():
        if name.startswith("test_") and inspect.isfunction(fn):
            params = set(inspect.signature(fn).parameters)
            if "env" in params and params <= {"env", "monkeypatch"}:
                runnable.append((name, fn, params))
    assert len(runnable) >= 3, f"expected the file's job tests, found {[n for n, _, _ in runnable]}"

    failures = []
    for n, (name, fn, params) in enumerate(runnable):
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("IDEAS_REPO", str(tmp_path / f"ideas-repo-{n}"))
            db = mongomock.MongoClient().forge
            db.settings.insert_one({"_id": "nikhil", "boardId": "board-nano", "breadboardId": "bb-400"})
            kwargs = {"env": db, **({"monkeypatch": mp} if "monkeypatch" in params else {})}
            try:
                fn(**kwargs)
            except Exception as e:                               # an assertion or anything else: the test did not pass
                failures.append(f"{name}: {type(e).__name__}: {str(e)[:400]}")
    assert not failures, "with no mechanical stage in the method these fail:\n" + "\n".join(failures)

    stray = [gates for gate_id, gates, _ in calls if gate_id == "mechanical_bench" and "mechanical_bench" not in gates]
    assert not stray, f"a cover was submitted to a job that has no mechanical stage: {stray[0]}"
    states = [r.get("state") for _, _, r in calls]
    assert "done" in states, "no new idea landed on main, so the helpers were not really run"
    assert "awaiting_merge" in states, "no change reached its merge review, so the helpers were not really run"
