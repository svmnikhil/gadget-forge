# Acceptance for W-48811183: a Space test run that fails on a missing package names the package.
#
# Fixed here, in api/app.py:
#   a background run that ends with an ImportError (ModuleNotFoundError included) whose .name is a non-empty
#   string keeps that name, and only that name (never the message), under the key 'module':
#     - in SPACE_TEST_OUT/last_run.json: {state, error, at, module}; module is null for any other failure
#       and for a finished run
#     - in GET /space-test's answer, beside state, error, rows and spaces; null when never run, running,
#       finished, or failed for another reason; a restarted viewer reads it back from the record
#   a record with no 'module' key (written before this change) or one whose module is not a string reads as null.
# Fixed here, in api/static/bench.html:
#   state failed with a module named: the Space test elements show the type name, the module's name (escaped),
#   the words 'not installed' and 'scripts/restart_viewer.command'.
#   state failed with module null or absent: #space-test-state says exactly 'The last Space test failed: <type>.'
# The page tests reuse the node harness of the kept W-6f792018 test and are skipped without node.
import importlib.util
import itertools
import json
import shutil
import sys
import threading
import time
from pathlib import Path

import mongomock
import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BENCH = ROOT / 'api' / 'static' / 'bench.html'
TOKEN = 'hf_MadeUpForTheMissingModule0123456789'
WORDS = 'extra-words-of-the-message'
_COUNT = itertools.count()

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ROWS = [{'space': 'one/Space-A', 'seed': 7, 'file': '/nowhere/7.png', 'ok': True, 'proportion_error_pct': 4.0,
         'outline_overlap': 0.8, 'sent': {'seed': 7}, 'seconds': 10.0, 'call_ok': True, 'call_error': None}]


class SpaceBroke(Exception):
    pass


def missing(name='gradio_client'):
    return ModuleNotFoundError('No module named ' + name + ' ' + WORDS + ' ' + TOKEN, name=name)


class StandIn:
    # stands in for the script module: run_live can wait, can fail, else writes the report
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
        (out / 'results.json').write_text(json.dumps({'render': str(render), 'reference_h_over_w': 1.2, 'rows': ROWS}))


@pytest.fixture
def viewer(tmp_path, monkeypatch):
    # viewer(**stand_in_args) -> (client, stand_in, out): a fresh copy of the app each call, like a restart
    from fastapi.testclient import TestClient

    import swarm.secrets as secrets
    store = tmp_path / 'store' / '.env'
    store.parent.mkdir()
    monkeypatch.setattr(secrets, 'DEFAULT_PATH', store)
    secrets.save(TOKEN, path=store)
    monkeypatch.setenv('MONGODB_URI', 'mongomock://x')
    out = tmp_path / 'm2a'

    def start(**kw):
        name = 'api_app_missing_module_' + str(next(_COUNT))
        spec = importlib.util.spec_from_file_location(name, ROOT / 'api' / 'app.py')
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, mod)
        spec.loader.exec_module(mod)
        monkeypatch.setattr(mod, '_db', mongomock.MongoClient().forge)
        monkeypatch.setattr(mod, 'SPACE_TEST_RENDER', tmp_path / 'massing.png')
        monkeypatch.setattr(mod, 'SPACE_TEST_OUT', out)
        s = StandIn(**kw)
        monkeypatch.setattr(mod, 'space_test_script', lambda: s)
        return TestClient(mod.app), s, out
    return start


def run(c, seconds=10):
    # start a run and give the answer (and its text) once it is no longer running
    assert c.post('/space-test/run').status_code == 200
    end = time.monotonic() + seconds
    while True:
        r = c.get('/space-test')
        got = r.json()
        if got['state'] != 'running':
            return got, r.text
        assert time.monotonic() < end, 'the run never stopped being running'
        time.sleep(0.02)


def record(out, state, seconds=5):
    # the record on disk once it says `state`
    f = Path(out) / 'last_run.json'
    end = time.monotonic() + seconds
    while True:
        try:
            text = f.read_text()
            got = json.loads(text)
            if got.get('state') == state:
                return got, text
        except (OSError, ValueError):
            pass
        assert time.monotonic() < end, 'no last_run.json saying ' + state + ' was written'
        time.sleep(0.02)


def test_a_missing_module_is_named_in_the_answer_and_the_record_and_after_a_restart(viewer):
    c, _, out = viewer(error=missing())
    got, text = run(c)
    assert got['state'] == 'failed' and got['error'] == 'ModuleNotFoundError'
    assert got.get('module') == 'gradio_client', 'GET /space-test must name the missing module under module'
    assert got['rows'] == [] and got['spaces'] == []
    assert WORDS not in text and TOKEN not in text, 'only the name of the module may be kept, never the message'

    rec, rec_text = record(out, 'failed')
    assert rec['error'] == 'ModuleNotFoundError' and rec.get('module') == 'gradio_client'
    assert isinstance(rec.get('at'), str) and rec['at']
    assert WORDS not in rec_text and TOKEN not in rec_text

    again, _, _ = viewer()
    r = again.get('/space-test')
    assert r.status_code == 200 and WORDS not in r.text and TOKEN not in r.text
    seen = r.json()
    assert seen['state'] == 'failed' and seen['error'] == 'ModuleNotFoundError'
    assert seen.get('module') == 'gradio_client', 'a restarted viewer must read the module from the record'
    assert seen['rows'] == [] and seen['spaces'] == []


def test_any_import_error_with_a_name_counts(viewer):
    c, _, out = viewer(error=ImportError('cannot import name Image ' + WORDS, name='PIL'))
    got, text = run(c)
    assert got['error'] == 'ImportError' and got.get('module') == 'PIL'
    assert WORDS not in text
    assert record(out, 'failed')[0].get('module') == 'PIL'


@pytest.mark.parametrize('error', [SpaceBroke(WORDS), ImportError(WORDS), SystemExit('no token')],
                         ids=['other_type', 'import_error_without_a_name', 'exit'])
def test_any_other_failure_has_a_null_module(viewer, error):
    c, _, out = viewer(error=error)
    got, _ = run(c)
    assert got['state'] == 'failed' and got['error'] == type(error).__name__
    assert 'module' in got and got['module'] is None
    rec, _ = record(out, 'failed')
    assert 'module' in rec and rec['module'] is None, 'the record always carries module, null when none is named'


def test_never_run_and_finished_have_a_null_module(viewer):
    c, _, out = viewer()
    first = c.get('/space-test').json()
    assert first['state'] == 'never_run' and 'module' in first and first['module'] is None
    got, _ = run(c)
    assert got['state'] == 'finished' and got['rows'] == ROWS
    assert 'module' in got and got['module'] is None
    rec, _ = record(out, 'finished')
    assert 'module' in rec and rec['module'] is None
    again, _, _ = viewer()
    seen = again.get('/space-test').json()
    assert seen['state'] == 'finished' and 'module' in seen and seen['module'] is None


def test_the_next_run_forgets_the_module_of_the_one_before(viewer):
    c, s, out = viewer(error=missing())
    assert run(c)[0].get('module') == 'gradio_client'
    record(out, 'failed')
    s.error, s.hold = None, True
    s.started.clear()
    try:
        assert c.post('/space-test/run').status_code == 200
        assert s.started.wait(5)
        now = c.get('/space-test').json()
        assert now['state'] == 'running' and 'module' in now and now['module'] is None
    finally:
        s.release.set()
    rec, _ = record(out, 'finished')
    assert rec['module'] is None
    end = time.monotonic() + 5
    while c.get('/space-test').json()['state'] == 'running':
        assert time.monotonic() < end
        time.sleep(0.02)
    done = c.get('/space-test').json()
    assert done['state'] == 'finished' and done['module'] is None


def test_an_old_or_odd_record_reads_as_no_module(viewer):
    c, _, out = viewer()
    out.mkdir(parents=True)
    old = {'state': 'failed', 'error': 'SpaceBroke', 'at': '2026-11-26T10:00:00+00:00'}
    for rec in (old, dict(old, module=None), dict(old, module=['gradio_client']), dict(old, module=5)):
        (out / 'last_run.json').write_text(json.dumps(rec))
        r = c.get('/space-test')
        assert r.status_code == 200, 'a record of ' + json.dumps(rec) + ' must not break the route'
        got = r.json()
        assert got['state'] == 'failed' and got['error'] == 'SpaceBroke'
        assert 'module' in got and got['module'] is None


def test_the_bench_page_knows_the_restart_script():
    text = BENCH.read_text()
    assert 'scripts/restart_viewer.command' in text, 'the Bench page never names the restart script'
    assert '.module' in text, 'the Bench page never reads the module named by GET /space-test'


def kept_page_test():
    # the node harness of the kept W-6f792018 test: run_page, shown, words
    f = HERE / 'test_w_6f792018_bench_space_test_button.py'
    spec = importlib.util.spec_from_file_location('kept_bench_page_harness', f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


needs_node = pytest.mark.skipif(not shutil.which('node'), reason='node is needed to run the page script')


def failed(error, **more):
    return dict({'state': 'failed', 'error': error, 'rows': [], 'spaces': []}, **more)


@needs_node
def test_the_page_names_the_module_and_says_to_restart(tmp_path):
    page = kept_page_test()
    case = failed('ModuleNotFoundError', module='gradio_client')
    snap = page.run_page(tmp_path, True, case, [['wait'], ['snap', 'open']])['open']
    said = page.words(page.shown(snap))
    assert 'ModuleNotFoundError' in said, 'the type of the failure must still be shown: ' + said
    assert 'gradio_client' in said, 'the missing module is not named: ' + said
    assert 'not installed' in said.lower(), 'nothing says the package is not installed: ' + said
    assert 'scripts/restart_viewer.command' in said, 'the restart script is not named: ' + said
    assert 'running' not in said.lower(), 'the page says running when no run is going: ' + said
    assert not snap['els']['space-test-run']['disabled'], 'a failed run can be tried again'

    odd = failed('ModuleNotFoundError', module='bad<i>name')
    snap = page.run_page(tmp_path, True, odd, [['wait'], ['snap', 'open']])['open']
    assert '<i>' not in page.shown(snap), 'the module name must be escaped before it is put on the page'


@needs_node
def test_the_page_keeps_its_old_line_when_no_module_is_named(tmp_path):
    page = kept_page_test()
    for case in (failed('SpaceBroke'), failed('SpaceBroke', module=None)):
        snap = page.run_page(tmp_path, True, case, [['wait'], ['snap', 'open']])['open']
        line = page.words(snap['els']['space-test-state']['html'])
        assert line == 'The last Space test failed: SpaceBroke.', line
        said = page.words(page.shown(snap))
        assert 'restart_viewer' not in said and 'not installed' not in said.lower(), said
