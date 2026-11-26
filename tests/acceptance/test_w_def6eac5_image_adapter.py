"""Acceptance for W-def6eac5, roadmap step 18: the image adapter, the part that needs no network.

No network and no real token. gradio_client is replaced by a stand-in placed in sys.modules, the secrets
store is pointed at a temporary file, the database is mongomock and the render is
swarm/plan/reference/massing.png.

The interface this test fixes:

  api/concepts.py           loads even when gradio_client cannot be imported (import it when a call is made).
    SPACE                   the one setting: which Space, its endpoint name and its keywords. Empty ({}) until
                            the director chooses a Space; this item leaves it empty. When chosen it is
                              {"space": "owner/name", "api_name": "/infer", "image": <keyword the render goes
                               under>, "image_as": "file" or "b64_json", "params": {other keywords}}
                            the same shape as an entry of CANDIDATES in scripts/m2a_space_test.py, plus "space".
    SEEDS                   three different whole numbers, one picture each.
    STORE                   a folder (git does not track it). A job's pictures are STORE/<job_id>/<file>.
    render_for(job)         the job's packing render as a path, or None when the job has none yet. Takes the
                            job's database record.
    SPACE, STORE and render_for are looked up on the module each time a request is served, so a test (and
    later the director's choice) can replace them.

  POST /jobs/{job_id}/concepts   body {"prompt": "..."}. Answers when the work is done. 404 for an unknown job.
      Otherwise always 200 with
        {"ok": true or false, "reason": null or one of "no_space", "no_token", "no_render", "no_answer",
         "message": one plain sentence, "images": [{"seed": 7, "file": "<name>.png"}, ...]}
      The token is read with swarm.secrets.get() (no path argument). With a Space, a token and a render it
      makes one gradio_client.Client (the Space name first, the token among the arguments) and for every
      seed in SEEDS calls client.predict(**keywords) with prompt, seed, api_name, the Space's params and the
      render under the Space's image keyword: handle_file(path) for "file", JSON text of a list holding the
      file's base64 for "b64_json". Each picture that comes back (a path, a dict with a path, base64, a data
      URL, or any of those first in a tuple) is stored as a PNG with its pixels unchanged. A seed that fails
      does not stop the others. No picture at all is "no_answer".
  GET /jobs/{job_id}/concepts    {"images": [...]}: what is stored for the job, same entries, in SEEDS order.

Nothing shown, logged, returned, written to the database or stored in a file ever holds the token.
"""
import base64
import importlib
import io
import json
import logging
import sys
import types
from pathlib import Path

import mongomock
import numpy as np
import pytest
from bson import ObjectId
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
RENDER = ROOT / "swarm" / "plan" / "reference" / "massing.png"
TOKEN = "hf_MadeUpForTheImageAdapterTest0123456789"
DECOY = "hf_DecoyFromTheEnvironmentNeverUseIt987"
PROMPT = "A compact desk lamp in matte white plastic, same camera and proportions as the grey massing model."

SPACE_FILE = {"space": "someone/Edits-A-Picture", "api_name": "/infer", "image": "input_image", "image_as": "file",
              "params": {"randomize_seed": False, "guidance_scale": 2.5, "steps": 20}}
SPACE_B64 = {"space": "another/Edits-From-Base64", "api_name": "/edit", "image": "images_b64_json",
             "image_as": "b64_json", "params": {"randomize_seed": False, "width": 768, "height": 768, "steps": 4}}

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class SpaceDown(Exception):
    pass


class CallBroke(Exception):
    pass


class Handle:
    def __init__(self, path):
        self.path = str(path)


def picture(index):
    """A small picture, different for each of the three seeds."""
    a = np.full((96, 96, 3), 235, dtype=np.uint8)
    a[10:40 + 10 * index, 20:50 + 5 * index] = (40, 40 + 20 * index, 200 - 30 * index)
    return Image.fromarray(a, "RGB")


class Fake:
    """Stands in for gradio_client: records every client and call, returns pictures in every accepted form."""

    def __init__(self, seeds, scratch, shift=0, fail_connect=False, fail_seeds=()):
        self.seeds, self.scratch, self.shift = list(seeds), Path(scratch), shift
        self.scratch.mkdir(parents=True, exist_ok=True)
        self.fail_connect, self.fail_seeds = fail_connect, set(fail_seeds)
        self.clients, self.calls = [], []

    def result(self, seed):
        i = self.seeds.index(seed)
        img = picture(i)
        path = self.scratch / f"returned_{i}.png"
        img.save(path)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode()
        forms = [str(path), {"path": str(path), "url": None}, "data:image/png;base64," + b64, b64]
        got = forms[(i + self.shift) % len(forms)]
        return (got, seed) if self.shift else got

    def module(self):
        fake = self

        class Client:
            def __init__(self, *args, **kwargs):
                self.space = args[0] if args else kwargs.get("src")
                fake.clients.append({"space": self.space, "args": args, "kwargs": kwargs})
                if fake.fail_connect:
                    raise SpaceDown(f"401 unauthorised for token {TOKEN}")

            def predict(self, *args, **kwargs):
                fake.calls.append({"space": self.space, "args": args, "kwargs": kwargs})
                seed = kwargs.get("seed")
                if seed in fake.fail_seeds:
                    raise CallBroke(f"the Space refused Bearer {TOKEN}")
                return fake.result(seed)

            def view_api(self, *args, **kwargs):
                return None

        m = types.ModuleType("gradio_client")
        m.Client = Client
        m.handle_file = Handle
        m.file = Handle
        return m


@pytest.fixture
def rig(tmp_path, monkeypatch, caplog):
    """The viewer's app on an empty database with one job, a temporary secrets file and picture store, decoy
    tokens in the environment and in ./.env, and api.concepts loaded while gradio_client cannot be imported."""
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("MONGODB_URI", "mongomock://x")
    from fastapi.testclient import TestClient

    from api import app as api_app
    import swarm.secrets as secrets

    monkeypatch.setitem(sys.modules, "gradio_client", None)     # importing it at load time would fail
    import api.concepts as concepts
    concepts = importlib.reload(concepts)
    seeds = list(concepts.SEEDS)
    assert len(seeds) == 3 and len(set(seeds)) == 3 and all(type(s) is int for s in seeds)

    store = tmp_path / "store" / ".env"
    store.parent.mkdir()
    monkeypatch.setattr(secrets, "DEFAULT_PATH", store)
    for key in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "HUGGINGFACEHUB_API_TOKEN"):
        monkeypatch.setenv(key, DECOY)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    (cwd / ".env").write_text(f"HF_TOKEN={DECOY}\n")
    monkeypatch.chdir(cwd)
    ideas = tmp_path / "ideas-repo"
    ideas.mkdir()
    monkeypatch.setenv("IDEAS_REPO", str(ideas))

    db = mongomock.MongoClient().forge
    monkeypatch.setattr(api_app, "_db", db)

    class R:
        pass
    r = R()
    r.concepts, r.secrets, r.store, r.tmp, r.db, r.seeds = concepts, secrets, store, tmp_path, db, seeds
    r.pictures = tmp_path / "concepts"
    r.default_render_for = concepts.render_for
    monkeypatch.setattr(concepts, "STORE", r.pictures)
    monkeypatch.setattr(concepts, "render_for", lambda job: RENDER)
    monkeypatch.setattr(concepts, "SPACE", {})

    def new_job():
        return str(db.jobs.insert_one({"createdBy": "demo", "ideaSlug": "desk-light", "prompt": "a desk light",
                                       "branch": "idea/demo/desk-light/one", "status": "open"}).inserted_id)
    r.new_job = new_job
    r.job = new_job()

    client, r.said = TestClient(api_app.app), []

    def post(job=None, prompt=PROMPT):
        resp = client.post(f"/jobs/{job or r.job}/concepts", json={"prompt": prompt})
        r.said.append(resp.text)
        return resp

    def get(job=None):
        resp = client.get(f"/jobs/{job or r.job}/concepts")
        r.said.append(resp.text)
        return resp
    r.post, r.get, r.client = post, get, client

    def choose(space):
        monkeypatch.setattr(concepts, "SPACE", json.loads(json.dumps(space)))
    r.choose = choose

    def use_default_render_for():
        monkeypatch.setattr(concepts, "render_for", r.default_render_for)
    r.use_default_render_for = use_default_render_for

    def fake(**kw):
        f = Fake(seeds, tmp_path / "scratch", **kw)
        monkeypatch.setitem(sys.modules, "gradio_client", f.module())
        return f
    r.fake = fake
    return r


def clean(r, capfd, caplog):
    """The token is in no response, no output, no log line, no database record and no file."""
    out, err = capfd.readouterr()
    records = json.dumps({name: list(r.db[name].find()) for name in r.db.list_collection_names()}, default=str)
    for secret in (TOKEN, DECOY):
        assert secret not in out, "a token was printed to stdout"
        assert secret not in err, "a token was printed to stderr"
        assert secret not in caplog.text, "a token was logged"
        assert secret not in records, "a token was written to the database"
        for text in r.said:
            assert secret not in text, "a token was sent in a response"
    for f in r.tmp.rglob("*"):
        assert TOKEN not in f.name
        if not f.is_file() or f == r.store or f == r.tmp / "cwd" / ".env":
            continue
        data = f.read_bytes()
        assert TOKEN.encode() not in data, f"the token was written to {f.name}"
        assert base64.b64encode(TOKEN.encode()) not in data, f"the token was written to {f.name}"


def plain(message):
    assert isinstance(message, str) and message.strip(), "there is no sentence saying what happened"
    assert "\n" not in message.strip() and len(message) <= 300, f"not one plain sentence: {message!r}"
    for word in ("Traceback", "SpaceDown", "CallBroke", "Exception", TOKEN, DECOY):
        assert word not in message, f"the sentence is not plain: {message!r}"
    return message.lower()


def refused(resp, reason):
    assert resp.status_code == 200, f"{reason} must be answered, not raised: {resp.status_code} {resp.text[:300]}"
    body = resp.json()
    assert body["ok"] is False
    assert body["reason"] == reason, f"expected {reason}, got {body.get('reason')}"
    assert body["images"] == []
    return plain(body["message"])


def stored_files(r):
    return [f for f in r.pictures.rglob("*") if f.is_file()] if r.pictures.exists() else []


def nothing_stored(r, job=None):
    listed = r.get(job)
    assert listed.status_code == 200 and listed.json()["images"] == []
    assert stored_files(r) == []


def the_rest_still_works(r, token_set):
    assert r.client.get("/secrets/hf-token").json() == {"set": token_set}
    assert r.client.get(f"/jobs/{r.job}").status_code == 200


def check_images(r, images, indexes, job=None):
    """`images` lists exactly the seeds at `indexes`, in order, and each file holds the picture that came back."""
    assert [i["seed"] for i in images] == [r.seeds[n] for n in indexes]
    names = [i["file"] for i in images]
    assert len(set(names)) == len(names)
    for entry, n in zip(images, indexes):
        name = entry["file"]
        assert isinstance(name, str) and name.lower().endswith(".png") and "/" not in name and "\\" not in name
        saved = r.pictures / (job or r.job) / name
        assert saved.is_file(), f"{name} is not stored beside the job"
        with Image.open(saved) as img:
            assert img.format == "PNG"
            got = np.asarray(img.convert("RGB"))
        assert np.array_equal(got, np.asarray(picture(n))), f"{name} is not the picture that came back"


def test_a_job_with_nothing_stored_lists_nothing(rig):
    resp = rig.get()
    assert resp.status_code == 200
    assert resp.json()["images"] == []


def test_an_unknown_job_is_not_found_and_nothing_is_called(rig):
    rig.secrets.save(TOKEN, path=rig.store)
    rig.choose(SPACE_FILE)
    fake = rig.fake()
    nobody = str(ObjectId())
    assert rig.post(nobody).status_code == 404
    assert rig.get(nobody).status_code == 404
    assert fake.clients == [] and fake.calls == []
    assert stored_files(rig) == []


def test_no_space_chosen_says_so_and_calls_nothing(rig, capfd, caplog):
    rig.secrets.save(TOKEN, path=rig.store)
    fake = rig.fake()
    said = refused(rig.post(), "no_space")
    assert "space" in said
    assert fake.clients == [] and fake.calls == []
    nothing_stored(rig)
    the_rest_still_works(rig, token_set=True)
    clean(rig, capfd, caplog)


def test_no_token_says_so_and_never_uses_one_from_the_environment(rig, capfd, caplog):
    rig.choose(SPACE_FILE)
    fake = rig.fake()
    assert rig.secrets.get() is None
    said = refused(rig.post(), "no_token")
    assert "token" in said
    assert fake.clients == [] and fake.calls == [], "no client and no call without a token from the store"
    nothing_stored(rig)
    the_rest_still_works(rig, token_set=False)
    clean(rig, capfd, caplog)


def test_a_job_with_no_packing_render_says_so_and_calls_nothing(rig, capfd, caplog):
    rig.secrets.save(TOKEN, path=rig.store)
    rig.choose(SPACE_FILE)
    rig.use_default_render_for()
    fake = rig.fake()
    said = refused(rig.post(), "no_render")
    assert "render" in said
    assert fake.clients == [] and fake.calls == []
    nothing_stored(rig)
    clean(rig, capfd, caplog)


@pytest.mark.parametrize("space,shift", [(SPACE_FILE, 0), (SPACE_B64, 1)], ids=["render-as-file", "render-as-base64"])
def test_three_pictures_are_asked_for_stored_beside_the_job_and_listed(rig, capfd, caplog, space, shift):
    rig.secrets.save(TOKEN, path=rig.store)
    rig.choose(space)
    fake = rig.fake(shift=shift)
    other = rig.new_job()

    resp = rig.post()
    assert resp.status_code == 200, resp.text[:300]
    body = resp.json()
    assert body["ok"] is True and body.get("reason") is None
    plain(body["message"])

    assert len(fake.clients) == 1, "one client for the chosen Space"
    made = fake.clients[0]
    assert made["space"] == space["space"]
    given = list(made["args"]) + list(made["kwargs"].values())
    assert TOKEN in given, "the client must be given the token from the secrets store"
    assert DECOY not in given

    assert [c["kwargs"].get("seed") for c in fake.calls] == rig.seeds
    render_b64 = base64.b64encode(RENDER.read_bytes()).decode()
    for c in fake.calls:
        kw = c["kwargs"]
        assert c["args"] == (), "everything is sent by keyword"
        assert kw["prompt"] == PROMPT
        assert kw["api_name"] == space["api_name"]
        for key, value in space["params"].items():
            assert kw[key] == value
        sent = kw[space["image"]]
        if space["image_as"] == "file":
            assert isinstance(sent, Handle), "the render goes through gradio_client's handle_file"
            assert Path(sent.path).read_bytes() == RENDER.read_bytes()
        else:
            assert json.loads(sent) == [render_b64], "the render goes as JSON text of a list holding its base64"

    check_images(rig, body["images"], [0, 1, 2])
    listed = rig.get()
    assert listed.status_code == 200
    assert listed.json()["images"] == body["images"]
    assert rig.get(other).json()["images"] == [], "another job's pictures are its own"
    the_rest_still_works(rig, token_set=True)
    clean(rig, capfd, caplog)


@pytest.mark.parametrize("how", ["cannot-connect", "every-call-fails"])
def test_no_answer_from_the_space_says_so_and_nothing_breaks(rig, capfd, caplog, how):
    rig.secrets.save(TOKEN, path=rig.store)
    rig.choose(SPACE_FILE)
    fake = rig.fake(fail_connect=True) if how == "cannot-connect" else rig.fake(fail_seeds=rig.seeds)
    said = refused(rig.post(), "no_answer")
    assert "space" in said
    assert len(fake.clients) >= 1, "the Space was never tried"
    if how == "every-call-fails":
        assert sorted(c["kwargs"].get("seed") for c in fake.calls) == sorted(rig.seeds), \
            "a failed call must not stop the other seeds"
    nothing_stored(rig)
    the_rest_still_works(rig, token_set=True)
    clean(rig, capfd, caplog)


def test_one_failed_seed_does_not_lose_the_other_two(rig, capfd, caplog):
    rig.secrets.save(TOKEN, path=rig.store)
    rig.choose(SPACE_FILE)
    fake = rig.fake(fail_seeds=[rig.seeds[1]])
    resp = rig.post()
    assert resp.status_code == 200, resp.text[:300]
    body = resp.json()
    assert body.get("reason") != "no_answer", "two pictures came back"
    plain(body["message"])
    assert [c["kwargs"].get("seed") for c in fake.calls] == rig.seeds
    check_images(rig, body["images"], [0, 2])
    assert rig.get().json()["images"] == body["images"]
    clean(rig, capfd, caplog)


def test_without_gradio_client_the_server_still_answers(rig, capfd, caplog):
    """gradio_client cannot be imported at all here: the adapter says the Space gave no answer and nothing breaks."""
    rig.secrets.save(TOKEN, path=rig.store)
    rig.choose(SPACE_FILE)
    assert sys.modules.get("gradio_client", "missing") is None
    refused(rig.post(), "no_answer")
    nothing_stored(rig)
    the_rest_still_works(rig, token_set=True)
    clean(rig, capfd, caplog)
