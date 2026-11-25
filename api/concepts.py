"""The image adapter: asks the chosen Hugging Face Space for three concept images of a job's packing render
and keeps them beside the job.

    make(job, prompt)  -> {"ok", "reason", "message", "images"}; one call to the Space per seed in SEEDS
    stored(job)        -> [{"seed": 7, "file": "concept_seed7.png"}, ...]: what is kept for the job, in SEEDS order
    render_for(job)    -> the job's packing render as a path, or None when it has none yet

The token comes from swarm.secrets.get(), here in the server process, and goes only to gradio_client. It is
never returned, logged, written to the database or to a file; an error is logged by its type alone, because
its message may repeat the token. gradio_client is imported only when a call is made. The pictures go from
the Space to the store and nowhere else.
"""
import base64
import binascii
import inspect
import io
import json
import logging
import os
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger(__name__)

# The one setting: which Space, its endpoint name and its keywords. Empty until the director chooses a Space.
# When chosen it is an entry of CANDIDATES in scripts/m2a_space_test.py, plus "space":
#   {"space": "owner/name", "api_name": "/infer", "image": <keyword the render goes under>,
#    "image_as": "file" or "b64_json", "params": {other keywords}}
SPACE = {}
SEEDS = [7, 11, 23]          # one picture each
STORE = ROOT / "data" / "concepts"      # a job's pictures are STORE/<job_id>/<file>; git does not track data/

PNG_MODES = ("1", "L", "LA", "P", "RGB", "RGBA", "I", "I;16")

MESSAGES = {
    "no_space": "No image Space has been chosen yet, so no concept images were asked for.",
    "no_token": "No Hugging Face token is set; set it on the bench page, then ask again.",
    "no_render": "This job has no packing render yet, so there is nothing to send to the image Space.",
    "no_answer": "The image Space did not answer, so no concept images were stored.",
}


def render_for(job):
    """The job's packing render as a path, or None when the job has none yet. Takes the job's database record."""
    named = (job or {}).get("packingRender")
    if not isinstance(named, str) or not named:
        return None
    path = Path(named)
    return path if path.is_file() else None


def picture_name(seed):
    return f"concept_seed{seed}.png"


def _folder(job):
    return Path(STORE) / str(job["_id"])


def stored(job):
    """What is kept for the job, in SEEDS order."""
    folder = _folder(job)
    return [{"seed": seed, "file": picture_name(seed)} for seed in SEEDS if (folder / picture_name(seed)).is_file()]


def _refuse(reason):
    return {"ok": False, "reason": reason, "message": MESSAGES[reason], "images": []}


def _picture_bytes(result):
    """The picture a Space returned, as bytes: a file path, a dict with a path, or base64 (bare or a data URL);
    any of those first in a tuple."""
    if isinstance(result, (list, tuple)) and result:
        result = result[0]
    if isinstance(result, dict):
        result = result.get("path") or result.get("image")
    if not isinstance(result, str) or not result:
        raise ValueError("the Space returned no picture")
    if result.startswith("data:"):
        return base64.b64decode(result.split(",", 1)[1])
    if os.path.exists(result):
        return Path(result).read_bytes()
    try:
        return base64.b64decode(result, validate=True)
    except binascii.Error:
        raise ValueError("the Space returned no picture") from None


def _save_picture(result, path):
    """Keep the picture as a PNG with its pixels unchanged. Nothing is written unless it is a readable picture."""
    img = Image.open(io.BytesIO(_picture_bytes(result)))
    img.load()
    if img.mode not in PNG_MODES:
        img = img.convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    try:
        tmp.write_bytes(buf.getvalue())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _render_argument(render, how, handle_file):
    if how == "b64_json":
        return json.dumps([base64.b64encode(Path(render).read_bytes()).decode()])
    return handle_file(str(render))


def _chosen():
    """The setting when it names a Space, an endpoint and the render's keyword; None when it is empty or half filled."""
    space = SPACE
    if not isinstance(space, dict):
        return None
    if not all(isinstance(space.get(k), str) and space.get(k) for k in ("space", "api_name", "image")):
        return None
    return space


def make(job, prompt):
    """Ask the chosen Space for one picture per seed and keep each beside the job. Never raises: with no Space,
    no token, no render or no answer it says which in one plain sentence."""
    space = _chosen()
    if space is None:
        return _refuse("no_space")
    try:
        from swarm import secrets
        token = secrets.get()
    except Exception:
        token = None
    if not token:
        return _refuse("no_token")
    try:
        render = render_for(job)
    except Exception as e:
        log.warning("concepts: the packing render could not be looked up (%s)", type(e).__name__)
        render = None
    if not render or not Path(render).is_file():
        return _refuse("no_render")

    try:
        from gradio_client import Client, handle_file
        # gradio_client named this argument hf_token before it named it token
        token_keyword = "hf_token" if "hf_token" in inspect.signature(Client.__init__).parameters else "token"
        client = Client(space["space"], **{token_keyword: token})
    except Exception as e:
        log.warning("concepts: could not connect to the Space (%s)", type(e).__name__)
        return _refuse("no_answer")

    images = []
    for seed in SEEDS:
        try:
            keywords = dict(space.get("params") or {}, prompt=prompt, seed=seed, api_name=space["api_name"])
            keywords[space["image"]] = _render_argument(render, space.get("image_as"), handle_file)
            result = client.predict(**keywords)
            _save_picture(result, _folder(job) / picture_name(seed))
        except Exception as e:
            log.warning("concepts: seed %s gave no picture (%s)", seed, type(e).__name__)
            continue
        images.append({"seed": seed, "file": picture_name(seed)})

    if not images:
        return _refuse("no_answer")
    if len(images) == len(SEEDS):
        message = f"All {len(SEEDS)} concept images were stored."
    else:
        message = f"{len(images)} of {len(SEEDS)} concept images were stored; the Space gave no picture for the rest."
    return {"ok": True, "reason": None, "message": message, "images": images}
