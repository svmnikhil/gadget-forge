"""Reference photo -> 3D mesh. Image search needs no key (DuckDuckGo); the 2D-to-3D conversion
uses Tripo (TRIPO_API_KEY). Every function raises on failure so the caller can fall back."""
import asyncio
import base64
import io
import os
from pathlib import Path

import requests


def enabled():
    return bool(os.environ.get("TRIPO_API_KEY"))


def search(query, n=8):
    from ddgs import DDGS
    hits = DDGS().images(query, max_results=n)
    return [h["image"] for h in hits if h.get("image")]


def download(urls, out_dir, keep=4):
    """Save up to `keep` usable images as PNG (<= 1024 px). Returns [(path, url)]."""
    from PIL import Image
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for url in urls:
        if len(saved) == keep:
            break
        try:
            r = requests.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            im = Image.open(io.BytesIO(r.content)).convert("RGB")
            if min(im.size) < 256:
                continue
            im.thumbnail((1024, 1024))
            p = out_dir / f"candidate-{len(saved)}.png"
            im.save(p)
            saved.append((p, url))
        except Exception:
            continue
    return saved


def data_url(path, px=512):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    im.thumbnail((px, px))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def to_glb(image_path, out_dir, timeout=220, beat=None):
    """Tripo image-to-model, geometry only. Returns the downloaded model path."""
    from tripo3d import TripoClient

    async def run():
        async with TripoClient(api_key=os.environ["TRIPO_API_KEY"]) as c:
            task_id = await c.image_to_model(image=str(image_path), texture=False, pbr=False, face_limit=20000)
            waiter = asyncio.ensure_future(c.wait_for_task(task_id, polling_interval=3, timeout=timeout))
            while not waiter.done():                    # keep the job's lease alive while the converter works
                await asyncio.wait([waiter], timeout=20)
                if beat:
                    beat()
            task = waiter.result()
            if str(getattr(task.status, "value", task.status)).lower() != "success":
                raise RuntimeError(f"Tripo task {task_id} ended as {task.status}")
            files = await c.download_task_models(task, str(out_dir))
            path = files.get("model") or files.get("base_model") or files.get("pbr_model")
            if not path:
                raise RuntimeError("Tripo returned no model file")
            return path, task_id

    return asyncio.run(run())


def load_dims(model_path):
    """Mesh extents with z up (glTF is y up). Returns (mesh, [x, y, z])."""
    import numpy as np
    import trimesh
    m = trimesh.load(str(model_path), force="mesh")
    m.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    return m, [float(v) for v in m.extents]


def write_stl(mesh, longest_mm, path):
    """Scale so the longest side is longest_mm, sit it on z = 0 centred on x, y. Returns (triangles, size)."""
    m = mesh.copy()
    m.apply_scale(longest_mm / max(m.extents))
    lo, hi = m.bounds
    m.apply_translation([-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]])
    m.export(str(path), file_type="stl")
    return len(m.faces), [round(float(v), 1) for v in m.extents]
