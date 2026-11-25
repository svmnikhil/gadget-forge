"""Acceptance for W-0f1176d7: the live part of scripts/m2a_space_test.py.

No network and no real token. gradio_client is replaced by a stand-in placed in sys.modules, and the
secrets store is pointed at a temporary file holding a made-up token.

The interface this test fixes:

  run_live(render, out)   reads the token with swarm.secrets.get() (no path argument), makes one
                          gradio_client.Client per Space in CANDIDATES (the Space name first, the token
                          among the arguments), and for every seed in SEEDS calls
                          client.predict(**keywords) with prompt, seed, api_name, the Space's params and
                          the render under the Space's "image" keyword (handle_file(path), or text
                          holding the file's base64). Saves each picture as out/picture_name(space, seed),
                          then runs write_report.
  results.json rows       keep the offline keys (space, seed, file, ok, proportion_error_pct,
                          outline_overlap) and, after a live run, also hold:
                            sent        {space, api_name, seed, prompt, params}
                            seconds     a number when the call worked
                            call_ok     True or False
                            call_error  the error's type name when the call did not work, else None
  main()                  reads sys.argv: [render] [out folder] [--live]. Without --live it does only
                          the offline part.
"""
import base64
import importlib.util
import io
import json
import sys
import types
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "m2a_space_test.py"
TOKEN = "hf_MadeUpForTheAcceptanceTest0123456789"
DECOY = "hf_DecoyFromTheEnvironmentNeverUseIt987"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class SpaceDown(Exception):
    pass


class CallBroke(Exception):
    pass


class Handle:
    def __init__(self, path):
        self.path = str(path)


def picture(space_index, seed):
    """A small picture that is different for every Space and seed, with an object on a plain background."""
    a = np.full((96, 96, 3), 235, dtype=np.uint8)
    a[10:50 + seed, 20:50 + 10 * space_index] = (40, 40 + seed, 60 + 50 * space_index)
    return Image.fromarray(a, "RGB")


class Fake:
    """Stands in for gradio_client: records every client and call, returns pictures in every accepted form."""

    def __init__(self, spaces, scratch, fail_connect=(), fail_call=()):
        self.spaces, self.scratch = list(spaces), Path(scratch)
        self.scratch.mkdir(parents=True, exist_ok=True)
        self.fail_connect, self.fail_call = set(fail_connect), set(fail_call)
        self.clients, self.calls = [], []

    def result(self, space, seed):
        si = self.spaces.index(space)
        img = picture(si, seed)
        path = self.scratch / f"returned_{si}_{seed}.png"
        img.save(path)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode()
        forms = {
            (0, 0): str(path),
            (0, 1): {"path": str(path), "url": None},
            (0, 2): "data:image/png;base64," + b64,
            (1, 0): b64,
            (1, 1): str(path),
            (1, 2): {"path": str(path)},
        }
        return forms[(si % 2, SEED_ORDER.index(seed) % 3)]

    def module(self):
        fake = self

        class Client:
            def __init__(self, *args, **kwargs):
                self.space = args[0] if args else kwargs.get("src")
                fake.clients.append({"space": self.space, "args": args, "kwargs": kwargs})
                if self.space in fake.fail_connect:
                    raise SpaceDown(f"401 unauthorised for token {TOKEN}")

            def predict(self, *args, **kwargs):
                fake.calls.append({"space": self.space, "args": args, "kwargs": kwargs})
                seed = kwargs.get("seed")
                if (self.space, seed) in fake.fail_call:
                    raise CallBroke(f"the Space refused Bearer {TOKEN}")
                return fake.result(self.space, seed)

            def view_api(self, *args, **kwargs):
                return None

        m = types.ModuleType("gradio_client")
        m.Client = Client
        m.handle_file = Handle
        m.file = Handle
        return m


SEED_ORDER = [7, 11, 23]


def load(name="m2a_space_test_under_test"):
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def bench(tmp_path, monkeypatch):
    """A temporary secrets file, a decoy token in the environment and in ./.env, and the script loaded."""
    import swarm.secrets as secrets
    store = tmp_path / "store" / ".env"
    store.parent.mkdir()
    monkeypatch.setattr(secrets, "DEFAULT_PATH", store)
    for key in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "HUGGINGFACEHUB_API_TOKEN"):
        monkeypatch.setenv(key, DECOY)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    (cwd / ".env").write_text(f"HF_TOKEN={DECOY}\n")
    monkeypatch.chdir(cwd)
    monkeypatch.setitem(sys.modules, "gradio_client", None)     # importing it at load time would fail
    mod = load()
    assert list(mod.SEEDS) == SEED_ORDER
    assert len(mod.CANDIDATES) >= 2

    class B:
        pass
    b = B()
    b.mod, b.secrets, b.store, b.tmp, b.out = mod, secrets, store, tmp_path, tmp_path / "out"

    def fake(**kw):
        f = Fake(mod.CANDIDATES, tmp_path / "scratch", **kw)
        monkeypatch.setitem(sys.modules, "gradio_client", f.module())
        return f
    b.fake = fake
    return b


def rows_of(out):
    data = json.loads((Path(out) / "results.json").read_text())
    return {(r["space"], r["seed"]): r for r in data["rows"]}, data["rows"]


def no_token_anywhere(b, capfd, caplog):
    out, err = capfd.readouterr()
    for secret in (TOKEN, DECOY):
        assert secret not in out, "a token was printed to stdout"
        assert secret not in err, "a token was printed to stderr"
        assert secret not in caplog.text, "a token was logged"
    for f in b.tmp.rglob("*"):
        if not f.is_file() or f == b.store or f == b.tmp / "cwd" / ".env":
            continue
        data = f.read_bytes()
        assert TOKEN.encode() not in data, f"the token was written to {f.name}"
        assert base64.b64encode(TOKEN.encode()) not in data, f"the token was written to {f.name}"
    return out, err


def is_the_render(value, render):
    if isinstance(value, Handle):
        return Path(value.path).resolve() == Path(render).resolve()
    return base64.b64encode(Path(render).read_bytes()).decode() in str(value)


def check_sent(mod, row, space, seed):
    sent = row["sent"]
    assert sent["space"] == space
    assert sent["api_name"] == mod.CANDIDATES[space]["api_name"]
    assert sent["seed"] == seed
    assert sent["prompt"] == mod.PROMPT
    assert sent["params"] == mod.CANDIDATES[space]["params"]


def test_loads_and_reports_offline_without_gradio_client(bench, capfd):
    mod = bench.mod
    assert callable(getattr(mod, "run_live", None)), "scripts/m2a_space_test.py has no run_live"
    space = list(mod.CANDIDATES)[0]
    bench.out.mkdir()
    picture(0, 7).save(bench.out / mod.picture_name(space, 7))
    mod.write_report(render=mod.RENDER, out=bench.out)
    by, rows = rows_of(bench.out)
    assert len(rows) == len(mod.CANDIDATES) * 3
    assert by[(space, 7)]["ok"] is True
    assert by[(space, 7)]["proportion_error_pct"] is not None
    assert by[(space, 7)]["outline_overlap"] is not None
    assert by[(space, 11)]["ok"] is False
    Image.open(bench.out / "contact_sheet.png").load()


def test_no_token_stops_before_any_client(bench, capfd):
    fake = bench.fake()
    assert bench.secrets.get() is None
    with pytest.raises(SystemExit) as stop:
        bench.mod.run_live(render=bench.mod.RENDER, out=bench.out)
    code = stop.value.code
    assert code not in (0, None), "with no token the script must stop with a non-zero exit"
    out, err = capfd.readouterr()
    said = " ".join([code if isinstance(code, str) else "", out, err]).lower()
    assert "hugging face token" in said
    assert "bench page" in said
    assert DECOY not in said and DECOY.lower() not in said
    assert fake.clients == [] and fake.calls == [], "no client and no call without a token from the store"


def test_live_sends_saves_and_reports_every_space_and_seed(bench, capfd, caplog):
    mod = bench.mod
    bench.secrets.save(TOKEN, path=bench.store)
    fake = bench.fake()
    mod.run_live(render=mod.RENDER, out=bench.out)

    spaces = list(mod.CANDIDATES)
    assert sorted(c["space"] for c in fake.clients) == sorted(spaces)
    for c in fake.clients:
        given = list(c["args"]) + list(c["kwargs"].values())
        assert TOKEN in given, "the client must be given the token from the secrets store"
        assert DECOY not in given
    assert sorted((c["space"], c["kwargs"].get("seed")) for c in fake.calls) == \
        sorted((s, seed) for s in spaces for seed in SEED_ORDER)
    for c in fake.calls:
        cand, kw = mod.CANDIDATES[c["space"]], c["kwargs"]
        assert kw["prompt"] == mod.PROMPT
        assert kw["api_name"] == cand["api_name"]
        for key, value in cand["params"].items():
            assert kw[key] == value
        assert is_the_render(kw[cand["image"]], mod.RENDER), "the render must be sent under the Space's image keyword"

    by, rows = rows_of(bench.out)
    assert len(rows) == len(spaces) * 3
    for si, space in enumerate(spaces):
        for seed in SEED_ORDER:
            saved = bench.out / mod.picture_name(space, seed)
            assert saved.exists(), f"{saved.name} was not saved"
            got = np.asarray(Image.open(saved).convert("RGB"))
            assert np.array_equal(got, np.asarray(picture(si, seed))), f"{saved.name} is not the picture that came back"
            row = by[(space, seed)]
            check_sent(mod, row, space, seed)
            assert row["call_ok"] is True
            assert row["call_error"] is None
            assert isinstance(row["seconds"], (int, float)) and not isinstance(row["seconds"], bool)
            assert row["seconds"] >= 0
            assert row["ok"] is True
            assert row["proportion_error_pct"] is not None and row["outline_overlap"] is not None
    Image.open(bench.out / "contact_sheet.png").load()
    no_token_anywhere(bench, capfd, caplog)


def test_failures_keep_their_rows_the_run_goes_on_and_the_token_stays_hidden(bench, capfd, caplog):
    mod = bench.mod
    bench.secrets.save(TOKEN, path=bench.store)
    spaces = list(mod.CANDIDATES)
    down, up = spaces[0], spaces[1]
    fake = bench.fake(fail_connect=[down], fail_call=[(up, 11)])
    mod.run_live(render=mod.RENDER, out=bench.out)

    assert sorted(c["kwargs"].get("seed") for c in fake.calls if c["space"] == up) == SEED_ORDER, \
        "a failed call must not stop the other seeds"
    by, rows = rows_of(bench.out)
    assert len(rows) == len(spaces) * 3
    for seed in SEED_ORDER:
        row = by[(down, seed)]
        check_sent(mod, row, down, seed)
        assert row["call_ok"] is False
        assert row["call_error"] == "SpaceDown"
        assert "seconds" in row
        assert row["ok"] is False
        assert not (bench.out / mod.picture_name(down, seed)).exists()
    broke = by[(up, 11)]
    check_sent(mod, broke, up, 11)
    assert broke["call_ok"] is False and broke["call_error"] == "CallBroke" and broke["ok"] is False
    assert "seconds" in broke
    for seed in (7, 23):
        row = by[(up, seed)]
        assert row["call_ok"] is True and row["call_error"] is None and row["ok"] is True
        assert (bench.out / mod.picture_name(up, seed)).exists()
    Image.open(bench.out / "contact_sheet.png").load()
    no_token_anywhere(bench, capfd, caplog)


def test_live_is_asked_for_with_a_flag(bench, monkeypatch, capfd, caplog):
    mod = bench.mod
    bench.secrets.save(TOKEN, path=bench.store)

    fake = bench.fake()
    offline = bench.tmp / "offline"
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), str(mod.RENDER), str(offline)])
    mod.main()
    assert fake.clients == [] and fake.calls == [], "without --live nothing may be called"
    by, rows = rows_of(offline)
    assert len(rows) == len(mod.CANDIDATES) * 3
    assert all(r["ok"] is False for r in rows)

    monkeypatch.setattr(sys, "argv", [str(SCRIPT), str(mod.RENDER), str(bench.out), "--live"])
    mod.main()
    assert len(fake.calls) == len(mod.CANDIDATES) * 3
    by, rows = rows_of(bench.out)
    assert len(rows) == len(mod.CANDIDATES) * 3
    assert all(r["call_ok"] is True and r["ok"] is True for r in rows)
    no_token_anywhere(bench, capfd, caplog)
