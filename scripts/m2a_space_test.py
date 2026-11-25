#!/usr/bin/env python3
"""M2a: choose the Hugging Face Space for Gadget Forge concept images.

Offline part: for the pictures the candidate Spaces returned, already saved in
an output folder as <space name after the slash>_seed<seed>.png, measure how
well each kept the packing render's proportions and camera, and write
results.json and contact_sheet.png with a row for every Space and seed.
A missing or unreadable picture still gets a row saying it did not work.

    .venv/bin/python scripts/m2a_space_test.py [render.png] [out folder]

Nothing here touches the network or needs a token; the part that calls the
Spaces is separate and imports gradio_client only inside itself.
"""
import json
import sys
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
CANDIDATES = {
    "mcp-tools/FLUX.1-Kontext-Dev": {
        "api_name": "/infer", "image": "input_image",
        "params": {"randomize_seed": False, "guidance_scale": 2.5, "steps": 20},
    },
    "prithivMLmods/Flux.2-Klein-Edit-Ultra-Fast": {
        "api_name": "/infer", "image": "images_b64_json",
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


def write_report(render=RENDER, out=OUT):
    """Measure every Space and seed's picture in `out` against `render`; write results.json and contact_sheet.png."""
    render, out = Path(render), Path(out)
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
            img = None
            if not path.exists():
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
        {"render": str(render), "reference_h_over_w": h_over_w(ref_mask), "rows": rows},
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


def main():
    args = sys.argv[1:]
    write_report(render=args[0] if args else RENDER, out=args[1] if len(args) > 1 else OUT)


if __name__ == "__main__":
    main()
