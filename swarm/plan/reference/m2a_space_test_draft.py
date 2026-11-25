#!/usr/bin/env python3
"""M2a: choose the Hugging Face Space for Gadget Forge concept images.

Sends one packing render and one prompt to each candidate Space, saves what
comes back, and measures how well each result kept the render's proportions
and camera. Run on the Mac from the repo folder:

    .venv/bin/pip install gradio_client pillow numpy
    HF_TOKEN=hf_...  .venv/bin/python scripts/m2a_space_test.py massing.png

HF_TOKEN is a Hugging Face *read* token (huggingface.co/settings/tokens).
It is read from the environment or from .env and is never printed.

NOT YET RUN. Written 2026-11-23 from the Spaces' published parameters; the
endpoint names below are the likely ones and are the first thing to check.
If a call fails, the script prints that Space's real API so it can be fixed.
"""
import base64, io, json, os, sys, time, traceback
from pathlib import Path

import numpy as np
from PIL import Image
from gradio_client import Client, handle_file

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


def token():
    t = os.environ.get("HF_TOKEN")
    if not t and Path(".env").exists():
        for line in Path(".env").read_text().splitlines():
            if line.startswith("HF_TOKEN="):
                t = line.split("=", 1)[1].strip().strip('"')
    if not t:
        sys.exit("Set HF_TOKEN (a Hugging Face read token) in the environment or in .env")
    return t


def as_image(result):
    """Spaces return a file path, a dict with a path/url, or base64. Accept all three."""
    if isinstance(result, (list, tuple)):
        result = result[0]
    if isinstance(result, dict):
        result = result.get("path") or result.get("url") or result.get("image")
    if isinstance(result, str) and os.path.exists(result):
        return Image.open(result).convert("RGB")
    if isinstance(result, str):
        raw = result.split(",", 1)[1] if result.startswith("data:") else result
        return Image.open(io.BytesIO(base64.b64decode(raw))).convert("RGB")
    raise ValueError(f"unrecognised result type: {type(result)}")


# --- candidates -----------------------------------------------------------
def kontext(client, path, seed):
    return client.predict(input_image=handle_file(path), prompt=PROMPT, seed=seed,
                          randomize_seed=False, guidance_scale=2.5, steps=20, api_name="/infer")


def klein(client, path, seed):
    b64 = base64.b64encode(Path(path).read_bytes()).decode()
    return client.predict(images_b64_json=json.dumps([b64]), prompt=PROMPT, seed=seed,
                          randomize_seed=False, width=SIZE, height=SIZE, steps=4,
                          guidance_scale=1.0, api_name="/infer")


CANDIDATES = {
    "mcp-tools/FLUX.1-Kontext-Dev": kontext,
    "prithivMLmods/Flux.2-Klein-Edit-Ultra-Fast": klein,
}


# --- measurement ----------------------------------------------------------
def silhouette(img, size=256):
    """Object mask: pixels that differ from the background colour sampled at the corners."""
    a = np.asarray(img.resize((size, size), Image.LANCZOS)).astype(float)
    corners = np.concatenate([a[:8, :8], a[:8, -8:], a[-8:, :8], a[-8:, -8:]]).reshape(-1, 3)
    bg = np.median(corners, axis=0)
    return np.linalg.norm(a - bg, axis=2) > 28


def measure(mask):
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return None
    return {"h_over_w": (ys.max() - ys.min()) / max(1, xs.max() - xs.min()),
            "cx": xs.mean() / mask.shape[1], "cy": ys.mean() / mask.shape[0]}


def overlap(a, b):
    union = (a | b).sum()
    return float((a & b).sum() / union) if union else 0.0


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    src = sys.argv[1]
    out = Path("data/m2a"); out.mkdir(parents=True, exist_ok=True)
    ref_img = Image.open(src).convert("RGB")
    ref_mask = silhouette(ref_img); ref = measure(ref_mask)
    print(f"input: height/width of outline = {ref['h_over_w']:.2f}")
    tok, rows = token(), []

    for space, call in CANDIDATES.items():
        try:
            client = Client(space, hf_token=tok)
        except Exception as e:
            print(f"\n{space}: could not connect ({e})"); continue
        for seed in SEEDS:
            t0 = time.time()
            try:
                img = as_image(call(client, src, seed))
            except Exception:
                print(f"\n{space} seed {seed}: call failed"); traceback.print_exc(limit=1)
                print("This Space's real API:"); client.view_api(); break
            name = out / f"{space.split('/')[1]}_seed{seed}.png"; img.save(name)
            mask = silhouette(img); m = measure(mask)
            rows.append({"space": space, "seed": seed, "file": str(name),
                         "seconds": round(time.time() - t0, 1),
                         "h_over_w": round(m["h_over_w"], 2) if m else None,
                         "proportion_error_pct": round(100 * abs(m["h_over_w"] - ref["h_over_w"]) / ref["h_over_w"], 1) if m else None,
                         "outline_overlap": round(overlap(ref_mask, mask), 2)})
            print(rows[-1])

    (out / "results.json").write_text(json.dumps({"input": src, "reference": ref, "rows": rows}, indent=1, default=float))
    if rows:
        tiles = [ref_img.resize((384, 384))] + [Image.open(r["file"]).resize((384, 384)) for r in rows]
        sheet = Image.new("RGB", (384 * len(tiles), 384), "white")
        for i, t in enumerate(tiles):
            sheet.paste(t, (384 * i, 0))
        sheet.save(out / "contact_sheet.png")
        print(f"\nSaved {len(rows)} images, results.json and contact_sheet.png in {out}/")
        print("Read: outline_overlap near 1 and proportion_error_pct near 0 mean the Space kept the render's structure.")
        print("A soft shadow lowers both a little; compare Spaces with each other, not against a fixed bar.")


if __name__ == "__main__":
    main()
