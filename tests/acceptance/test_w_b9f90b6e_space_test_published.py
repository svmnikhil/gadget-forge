# Acceptance for W-b9f90b6e: results.json gains a top-level key `published`.
#
# The interface this test fixes:
#   run_live: when a call to a connected Space fails, ask that Space's client once for
#     client.view_api(return_format='dict') (other keywords allowed) and keep under
#     published[space] = {'endpoints': {name: [parameter, ...]}} every NAMED endpoint; each
#     parameter, in the published order, is {'name', 'type', 'required': True} when it has no
#     default, or {'name', 'type', 'default': value} when it has one. `name` is the description's
#     parameter_name, `type` its python_type's type. A token-like default is never written.
#   If view_api raises: published[space] = {'error': <type name>} and the run goes on.
#   A Space whose calls all worked has no entry. No failed call, or the offline write_report:
#     published == {}.
#   Never the text of an error, never the token. Rows keep their keys.
# No network and no real token: gradio_client is a stand-in in sys.modules.
import importlib.util
import json
import sys
import types
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'scripts' / 'm2a_space_test.py'
TOKEN = 'hf_MadeUpForThePublishedTest0123456789'
MESSAGE = 'Zebra-parameter-quarrel-4417'
SEEDS = [7, 11, 23]
ROW_KEYS = {'space', 'seed', 'file', 'ok', 'proportion_error_pct', 'outline_overlap', 'sent', 'seconds',
            'call_ok', 'call_error'}

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def param(name, kind, has_default=False, default=None):
    return {'label': name.title(), 'parameter_name': name, 'parameter_has_default': has_default,
            'parameter_default': default, 'type': {'type': 'string'},
            'python_type': {'type': kind, 'description': ''}, 'component': 'Textbox', 'example_input': 'x'}


DESCRIPTION = {
    'named_endpoints': {
        '/infer': {'parameters': [param('prompt', 'str'), param('images_b64', 'str'),
                                  param('seed', 'float', True, 0), param('guidance', 'float', True, 1.5),
                                  param('note', 'str', True, TOKEN)],
                   'returns': [{'label': 'Result', 'python_type': {'type': 'filepath', 'description': ''}}]},
        '/update_dimensions': {'parameters': [param('image_list', 'list')], 'returns': []},
    },
    'unnamed_endpoints': {'0': {'parameters': [param('hidden', 'str')], 'returns': []}},
}


class Unfetchable(Exception):
    pass


class Handle:
    def __init__(self, path):
        self.path = str(path)


class Fake:
    def __init__(self, scratch, fail=(), no_description=()):
        self.scratch, self.fail, self.no_description = Path(scratch), set(fail), set(no_description)
        self.scratch.mkdir(parents=True, exist_ok=True)
        self.asked = []

    def module(self):
        fake = self

        class Client:
            def __init__(self, *args, **kwargs):
                self.space = args[0] if args else kwargs.get('src')

            def predict(self, *args, **kwargs):
                if self.space in fake.fail:
                    raise ValueError(MESSAGE + ' Bearer ' + TOKEN)
                a = np.full((96, 96, 3), 235, dtype=np.uint8)
                a[10:60, 20:60] = (40, 50, 60)
                path = fake.scratch / 'returned.png'
                Image.fromarray(a, 'RGB').save(path)
                return str(path)

            def view_api(self, *args, **kwargs):
                fake.asked.append({'space': self.space, 'args': args, 'kwargs': kwargs})
                if self.space in fake.no_description:
                    raise Unfetchable(MESSAGE + ' ' + TOKEN)
                if kwargs.get('return_format') != 'dict' and 'dict' not in args:
                    print('Client.predict() Usage Info ' + MESSAGE)
                    return None
                return json.loads(json.dumps(DESCRIPTION))

        m = types.ModuleType('gradio_client')
        m.Client = Client
        m.handle_file = Handle
        m.file = Handle
        return m


@pytest.fixture
def bench(tmp_path, monkeypatch):
    import swarm.secrets as secrets
    store = tmp_path / 'store' / '.env'
    store.parent.mkdir()
    monkeypatch.setattr(secrets, 'DEFAULT_PATH', store)
    secrets.save(TOKEN, path=store)
    monkeypatch.setitem(sys.modules, 'gradio_client', None)
    spec = importlib.util.spec_from_file_location('m2a_space_test_published', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert len(mod.CANDIDATES) >= 2

    class B:
        pass
    b = B()
    b.mod, b.store, b.tmp, b.out, b.spaces = mod, store, tmp_path, tmp_path / 'out', list(mod.CANDIDATES)

    def fake(**kw):
        f = Fake(tmp_path / 'scratch', **kw)
        monkeypatch.setitem(sys.modules, 'gradio_client', f.module())
        return f
    b.fake = fake
    return b


def results(b):
    return json.loads((b.out / 'results.json').read_text())


def nothing_leaked(b, capfd):
    out, err = capfd.readouterr()
    for secret in (TOKEN, MESSAGE):
        assert secret not in out and secret not in err, 'the token or an error message was printed'
        for f in b.tmp.rglob('*'):
            if f.is_file() and f != b.store:
                assert secret.encode() not in f.read_bytes(), 'the token or an error message is in ' + f.name


def test_offline_report_has_an_empty_published(bench, capfd):
    bench.mod.write_report(render=bench.mod.RENDER, out=bench.out)
    data = results(bench)
    assert len(data['rows']) == len(bench.spaces) * 3
    assert 'published' in data, 'results.json has no top-level key published'
    assert data['published'] == {}


def test_a_space_whose_calls_fail_gets_its_published_api(bench, capfd):
    good, bad = bench.spaces[0], bench.spaces[1]
    fake = bench.fake(fail=[bad])
    bench.mod.run_live(render=bench.mod.RENDER, out=bench.out)
    data = results(bench)
    assert len(data['rows']) == len(bench.spaces) * 3
    for row in data['rows']:
        assert ROW_KEYS <= set(row), 'a row lost a key'
        assert row['call_ok'] is (row['space'] == good)
        if row['space'] == bad:
            assert row['call_error'] == 'ValueError'
    published = data['published']
    assert list(published) == [bad], 'only the Space with a failed call gets an entry'
    assert set(published[bad]) == {'endpoints'}
    endpoints = published[bad]['endpoints']
    assert set(endpoints) == {'/infer', '/update_dimensions'}, 'every named endpoint and no unnamed one'
    infer = endpoints['/infer']
    assert [p['name'] for p in infer[:4]] == ['prompt', 'images_b64', 'seed', 'guidance'], 'parameters in order'
    assert [p['type'] for p in infer[:4]] == ['str', 'str', 'float', 'float']
    for p in infer[:2]:
        assert p.get('required') is True and 'default' not in p
    assert infer[2]['default'] == 0 and infer[3]['default'] == 1.5
    for p in infer[2:4]:
        assert p.get('required') is not True
    for p in infer:
        assert set(p) <= {'name', 'type', 'required', 'default'}, 'nothing else of a parameter is kept'
    assert len(infer) <= 5
    assert endpoints['/update_dimensions'] == [{'name': 'image_list', 'type': 'list', 'required': True}]
    asked = [a for a in fake.asked if a['space'] == bad]
    assert asked, 'the failed Space was never asked for its API description'
    assert all(a['kwargs'].get('return_format') == 'dict' for a in asked), 'ask with return_format=dict'
    nothing_leaked(bench, capfd)


def test_a_description_that_cannot_be_fetched_is_an_error_type_and_the_run_goes_on(bench, capfd):
    first, second = bench.spaces[0], bench.spaces[1]
    bench.fake(fail=bench.spaces, no_description=[first])
    bench.mod.run_live(render=bench.mod.RENDER, out=bench.out)
    data = results(bench)
    assert len(data['rows']) == len(bench.spaces) * 3
    assert all(row['call_ok'] is False for row in data['rows'])
    published = data['published']
    assert published[first] == {'error': 'Unfetchable'}
    assert set(published[second]['endpoints']) == {'/infer', '/update_dimensions'}
    Image.open(bench.out / 'contact_sheet.png').load()
    nothing_leaked(bench, capfd)


def test_when_every_call_works_published_is_empty(bench, capfd):
    bench.fake()
    bench.mod.run_live(render=bench.mod.RENDER, out=bench.out)
    data = results(bench)
    assert all(row['call_ok'] is True and row['ok'] is True for row in data['rows'])
    assert data['published'] == {}
    nothing_leaked(bench, capfd)
