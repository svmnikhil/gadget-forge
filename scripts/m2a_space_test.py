#!/usr/bin/env python3
"""M2a: choose the Hugging Face Space for Gadget Forge concept images.

Offline part: for the pictures the candidate Spaces returned, already saved in
an output folder as <space name after the slash>_seed<seed>.png, measure how
well each kept the packing render's proportions and camera, and write
results.json and contact_sheet.png with a row for every Space and seed.
A missing or unreadable picture still gets a row saying it did not work.

    .venv/bin/python scripts/m2a_space_test.py [render.png] [out folder]

Nothing above touches the network or needs a token.

Live part, only with --live: send the render and the prompt to every candidate
Space for every seed, save the pictures that come back in the output folder,
then write the same report, each row also holding what was sent, the seconds
the call took and whether it worked. A Space with a failed call also gets, under
`published` in results.json, the named endpoints and parameters it publishes.

    .venv/bin/python scripts/m2a_space_test.py [render.png] [out folder] --live

The live part needs gradio_client, imported only inside itself, and a Hugging
Face token, set on the bench page and read from the secrets store when the
script runs. The token is never printed or written anywhere; an error is
recorded by its type alone, because its message may repeat the token.
"""
import base64
import io
import json
import os
import re
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
RENDER = ROOT / "swarm" / "plan" / "reference" / "massing.png"
OUT = ROOT / "data" / "m2a"

PROMPT = (
    "Turn this grey block massing model into a finished consumer product: a compact desk lamp. "
    "Keep the exact same camera angle, proportions and layout: rectangular base, thin vertical neck "
    "at the rear right, horizontal head at the top pointing its light downward, one push button on "
    "the top of the base at the front left. Single material, matte white 3D-printed plastic, softly "
    "rounded edges, a visible seam line around the base. Plain light grey studio background, soft "
    "shadow. No text, no logos, no extra parts."
)
SEEDS = [7, 11, 23]          # three candidates per Space, as the concept stage will ask for
SIZE = 768

# The Spaces' published parameters (not yet checked against a live call).
# "image" is the keyword the render goes under; "image_as" is how it is sent:
# "file" (gradio_client's handle_file) or "b64_json" (JSON text of a list holding the file's base64).
CANDIDATES = {
    "mcp-tools/FLUX.1-Kontext-Dev": {
        "api_name": "/infer", "image": "input_image", "image_as": "file",
        "params": {"randomize_seed": False, "guidance_scale": 2.5, "steps": 20},
    },
    "prithivMLmods/Flux.2-Klein-Edit-Ultra-Fast": {
        "api_name": "/infer", "image": "images_b64_json", "image_as": "b64_json",
        "params": {"randomize_seed": False, "width": SIZE, "height": SIZE, "steps": 4, "guidance_scale": 1.0},
    },
}

THRESHOLD = 28               # RGB distance from the background that counts as object
TILE = 256


def picture_name(space, seed):
    return f"{space.split('/')[1]}_seed{seed}.png"


# --- measurement ----------------------------------------------------------
def silhouette(img):
    """Object mask: pixels that differ from the background colour sampled at the corners."""
    a = np.asarray(img.convert("RGB")).astype(float)
    k = max(1, min(8, a.shape[0] // 4, a.shape[1] // 4))
    corners = np.concatenate([a[:k, :k], a[:k, -k:], a[-k:, :k], a[-k:, -k:]]).reshape(-1, 3)
    bg = np.median(corners, axis=0)
    return np.linalg.norm(a - bg, axis=2) > THRESHOLD


def h_over_w(mask):
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return None
    return (ys.max() - ys.min() + 1) / (xs.max() - xs.min() + 1)


def proportion_error_pct(ref_mask, mask):
    """Percent difference of the outline's height/width from the reference's; None if either is empty."""
    ref, got = h_over_w(ref_mask), h_over_w(mask)
    if ref is None or got is None:
        return None
    return float(100 * abs(got - ref) / ref)


def _same_shape(mask, shape):
    if mask.shape == shape:
        return mask
    img = Image.fromarray(mask.astype(np.uint8) * 255).resize((shape[1], shape[0]), Image.NEAREST)
    return np.asarray(img) > 127


def overlap(a, b):
    """Intersection over union; b is stretched to a's size when they differ."""
    b = _same_shape(b, a.shape)
    union = (a | b).sum()
    return float((a & b).sum() / union) if union else 0.0


# --- report ---------------------------------------------------------------
def _tile(img, label):
    t = Image.new("RGB", (TILE, TILE + 20), "white")
    if img is not None:
        t.paste(img.convert("RGB").resize((TILE, TILE)), (0, 20))
    else:
        t.paste(Image.new("RGB", (TILE, TILE), (128, 128, 128)), (0, 20))
    ImageDraw.Draw(t).text((4, 4), label, fill="black")
    return t


def write_report(render=RENDER, out=OUT, calls=None, published=None):
    """Measure every Space and seed's picture in `out` against `render`; write results.json and contact_sheet.png.

    `calls`, after a live run, maps (space, seed) to that call's record (sent, seconds, call_ok, call_error);
    each is added to its row, and a call that did not work is not measured.
    `published`, after a live run, maps each Space with a failed call to the API it publishes; it is
    written beside the rows, and is empty without a live run.
    """
    render, out = Path(render), Path(out)
    calls = calls or {}
    out.mkdir(parents=True, exist_ok=True)
    ref_img = Image.open(render).convert("RGB")
    ref_mask = silhouette(ref_img)
    rows, sheet_rows = [], []

    for space in CANDIDATES:
        tiles = [_tile(ref_img, "render")]
        for seed in SEEDS:
            path = out / picture_name(space, seed)
            row = {"space": space, "seed": seed, "file": str(path), "ok": False,
                   "proportion_error_pct": None, "outline_overlap": None}
            call = calls.get((space, seed))
            if call is not None:
                row.update(call)
            img = None
            if call is not None and not call["call_ok"]:
                row["error"] = f"call failed: {call['call_error']}"
            elif not path.exists():
                row["error"] = "picture missing"
            else:
                try:
                    img = Image.open(path)
                    img.load()
                    img = img.convert("RGB")
                except Exception as e:
                    img = None
                    row["error"] = f"picture unreadable: {type(e).__name__}"
            if img is not None:
                mask = silhouette(img)
                err = proportion_error_pct(ref_mask, mask)
                if err is None:
                    row["error"] = "no object found in the picture"
                else:
                    row.update(ok=True, proportion_error_pct=round(err, 3),
                               outline_overlap=round(overlap(ref_mask, mask), 4))
            rows.append(row)
            label = f"{space.split('/')[1]} seed {seed}"
            if row["ok"]:
                label += f"  err {row['proportion_error_pct']:.1f}%  iou {row['outline_overlap']:.2f}"
            else:
                label += f"  FAILED: {row['error']}"
            tiles.append(_tile(img, label))
        sheet_rows.append(tiles)

    (out / "results.json").write_text(json.dumps(
        {"render": str(render), "reference_h_over_w": h_over_w(ref_mask), "rows": rows,
         "published": dict(published or {})},
        indent=1, default=float))

    w, h = TILE, TILE + 20
    sheet = Image.new("RGB", (w * (1 + len(SEEDS)), h * len(sheet_rows)), "white")
    for r, tiles in enumerate(sheet_rows):
        for c, t in enumerate(tiles):
            sheet.paste(t, (w * c, h * r))
    sheet.save(out / "contact_sheet.png")

    for row in rows:
        if row["ok"]:
            print(f"{row['space']} seed {row['seed']}: proportion error {row['proportion_error_pct']:.1f}%, "
                  f"outline overlap {row['outline_overlap']:.2f}")
        else:
            print(f"{row['space']} seed {row['seed']}: did not work ({row['error']})")
    print(f"Wrote results.json and contact_sheet.png in {out}/")


# --- live -----------------------------------------------------------------
def _picture_bytes(result):
    """The picture a Space returned, as bytes: a file path, a dict with path or url, or base64 (bare or a data URL)."""
    if isinstance(result, (list, tuple)) and result:
        result = result[0]
    if isinstance(result, dict):
        found = result.get("path")
        if not (isinstance(found, str) and os.path.exists(found)):
            found = result.get("url") or found or result.get("image")
        result = found
    if not isinstance(result, str) or not result:
        raise ValueError("the Space returned no picture")
    if result.startswith("data:"):
        return base64.b64decode(result.split(",", 1)[1])
    if os.path.exists(result):
        return Path(result).read_bytes()
    if result.startswith(("http://", "https://")):
        from urllib.request import urlopen
        with urlopen(result, timeout=120) as response:      # the token is not sent with this
            return response.read()
    return base64.b64decode(result)


def _save_picture(result, path):
    img = Image.open(io.BytesIO(_picture_bytes(result)))
    img.load()
    img.convert("RGB").save(path, format="PNG")


def _render_argument(render, how, handle_file):
    if how == "b64_json":
        return json.dumps([base64.b64encode(Path(render).read_bytes()).decode()])
    return handle_file(str(render))


def _seconds(since):
    return round(time.monotonic() - since, 2)


def _token_like(value, token):
    """Whether `value`, written as JSON, would hold the token or something that looks like one."""
    text = json.dumps(value)
    return bool(token and token in text) or "bearer " in text.lower() or bool(re.search(r"hf_[A-Za-z0-9]{8,}", text))


def _published(client, token):
    """What a connected Space publishes: every named endpoint and its parameters, in order.

    Each parameter is {name, type, required: True}, or {name, type, default} when it has a default.
    A default that looks like a token, or that JSON cannot hold, is left out, so that parameter has
    name and type alone. If the description cannot be fetched or read, {error: <type name>}.
    """
    try:
        description = client.view_api(return_format="dict")
        endpoints = {}
        for endpoint, info in description["named_endpoints"].items():
            parameters = []
            for p in info.get("parameters") or []:
                kept = {"name": p.get("parameter_name"), "type": (p.get("python_type") or {}).get("type")}
                if not p.get("parameter_has_default"):
                    kept["required"] = True
                else:
                    default = p.get("parameter_default")
                    try:
                        if not _token_like(default, token):
                            kept["default"] = default
                    except (TypeError, ValueError):
                        pass
                parameters.append(kept)
            endpoints[str(endpoint)] = parameters
        if _token_like(endpoints, token):
            return {"error": "TokenLikeText"}
        return {"endpoints": endpoints}
    except Exception as e:
        return {"error": type(e).__name__}


def run_live(render=RENDER, out=OUT):
    """Send `render` and PROMPT to every Space in CANDIDATES for every seed, save the pictures in `out`, write the report.

    The token comes from the secrets store, here in this process, and goes only to gradio_client. Nothing
    of an error but its type is printed or kept. A Space that cannot be connected to, or a call that fails,
    still gets its rows and the run goes on.
    """
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from swarm import secrets
    token = secrets.get()
    if not token:
        sys.exit("A Hugging Face token is needed to call the Spaces. Set it on the bench page, then run this again.")

    import inspect
    from gradio_client import Client, handle_file

    # gradio_client named this argument hf_token before it named it token
    token_keyword = "hf_token" if "hf_token" in inspect.signature(Client.__init__).parameters else "token"
    render, out = Path(render), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    calls, published = {}, {}

    for space, cand in CANDIDATES.items():
        def record(seed, seconds, error=None):
            calls[(space, seed)] = {
                "sent": {"space": space, "api_name": cand["api_name"], "seed": seed, "prompt": PROMPT,
                         "params": dict(cand["params"])},
                "seconds": seconds, "call_ok": error is None, "call_error": error}

        t0 = time.monotonic()
        try:
            client = Client(space, **{token_keyword: token})
        except Exception as e:
            took = _seconds(t0)
            print(f"{space}: could not connect ({type(e).__name__})")
            for seed in SEEDS:
                record(seed, took, type(e).__name__)
            continue
        for seed in SEEDS:
            t0 = time.monotonic()
            try:
                keywords = dict(cand["params"], prompt=PROMPT, seed=seed, api_name=cand["api_name"])
                keywords[cand["image"]] = _render_argument(render, cand.get("image_as"), handle_file)
                result = client.predict(**keywords)
                took = _seconds(t0)
                _save_picture(result, out / picture_name(space, seed))
            except Exception as e:
                record(seed, _seconds(t0), type(e).__name__)
                print(f"{space} seed {seed}: call failed ({type(e).__name__})")
                continue
            record(seed, took)
            print(f"{space} seed {seed}: picture back in {took:.1f} s")
        if not all(calls[(space, seed)]["call_ok"] for seed in SEEDS):
            # what the Space really takes, so CANDIDATES can be corrected without the network
            published[space] = _published(client, token)
            if "error" in published[space]:
                print(f"{space}: could not get its published API ({published[space]['error']})")
            else:
                print(f"{space}: kept its published API ({len(published[space]['endpoints'])} named endpoints)")

    write_report(render=render, out=out, calls=calls, published=published)


def main():
    args = [a for a in sys.argv[1:] if a != "--live"]
    render, out = args[0] if args else RENDER, args[1] if len(args) > 1 else OUT
    if "--live" in sys.argv[1:]:
        run_live(render=render, out=out)
    else:
        write_report(render=render, out=out)


if __name__ == "__main__":
    main()
