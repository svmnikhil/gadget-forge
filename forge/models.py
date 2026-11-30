"""3D models of the bench parts: fetched as STEP files from a short list of trusted libraries, scaled to millimetres,
turned and moved so the legs stand in the part's own breadboard holes, and saved as a mesh the viewer and the
placer use.

Nothing is drawn by hand and nothing is stretched to fit. The model is taken as published; code works out its
unit by comparing its footprint with the datasheet size, tries the four quarter turns, and keeps the one whose legs
land nearest the holes. If the legs miss the holes by more than a bent lead allows, or the size disagrees with the
datasheet, the model is refused with the reason and the part stays a box at its datasheet size.

  python -m forge.models            fetch every part listed in catalogue/models/sources.json
  python -m forge.models res-tht    fetch one
"""
import json
import math
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "catalogue" / "models"
ALLOWED = ("https://raw.githubusercontent.com/KiCad/kicad-packages3D/",)      # libraries a model may be fetched from
PITCH = 2.54
GAP_ROWS = 3                      # rows e and f, either side of the centre gap, are three pitches apart
UNITS = {"mm": 1.0, "inch": 25.4, "m": 1000.0, "cm": 10.0}
MAX_BYTES = 20_000_000
LEG_MISS_MM = 1.5                 # a lead bends this far to reach its hole; further and the model is the wrong part
SIZE_TOL = 0.35                   # the model's footprint may differ from the datasheet's by this share


def sources():
    f = DIR / "sources.json"
    return json.loads(f.read_text())["parts"] if f.exists() else {}


def records():
    """{partId: the saved model's record}."""
    f = DIR / "models.json"
    return json.loads(f.read_text()) if f.exists() else {}


def holes_of(part):
    """The part's own holes as [x, y] in millimetres, x along the columns from its first pin, y up the page (towards
    the top rail). A pin that straddles the centre gap has one hole on each side of it."""
    out = []
    for pin in part["pins"]:
        for dc, h in pin["at"]:
            if h == "both":
                out += [[dc * PITCH, GAP_ROWS * PITCH / 2], [dc * PITCH, -GAP_ROWS * PITCH / 2]]
            else:
                out.append([dc * PITCH, 0.0])
    return out


def _legs(mesh):
    """Where the model's legs go down through the board: the centre of each cluster of points below its seating plane."""
    import numpy as np
    low = mesh.vertices[mesh.vertices[:, 2] < -1.0][:, :2]
    legs = []
    for p in low:
        for leg in legs:
            if np.linalg.norm(leg["sum"] / leg["n"] - p) < 1.2:
                leg["sum"], leg["n"] = leg["sum"] + p, leg["n"] + 1
                break
        else:
            legs.append({"sum": p.copy(), "n": 1})
    return [leg["sum"] / leg["n"] for leg in legs]


def fit(mesh, part):
    """-> (the mesh in the part's frame, record) or (None, reason). The part's frame: origin at the middle of its
    holes on the breadboard's top surface, x along the columns, y up the page, z up."""
    import numpy as np
    import trimesh
    box = part.get("footprint_mm") or (part.get("mech") or {}).get("bbox")
    if not box:
        return None, "the part has no datasheet size to hold the model to"
    want = sorted(box[:2])
    body = mesh.vertices[mesh.vertices[:, 2] > 0.2]
    if not len(body):
        return None, "the model has nothing above its seating plane"
    have = sorted((body[:, :2].max(axis=0) - body[:, :2].min(axis=0)).tolist())
    unit = next((u for u, k in UNITS.items() if all(abs(h * k - w) <= SIZE_TOL * w + 0.8 for h, w in zip(have, want))), None)
    if unit is None:
        return None, (f"the model's footprint is {have[0]:.1f} x {have[1]:.1f} in its own units; the datasheet says "
                      f"{want[0]:.1f} x {want[1]:.1f} mm, and no unit makes them agree")
    mesh = mesh.copy()
    mesh.apply_scale(UNITS[unit])
    holes = np.array(holes_of(part))
    legs = np.array(_legs(mesh))
    if len(legs) != len(holes):
        return None, f"the model has {len(legs)} legs; the part has {len(holes)} holes"
    best = None
    for turn in (0, 90, 180, 270):
        a = math.radians(turn)
        rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
        moved = legs @ rot.T
        moved = moved - moved.mean(axis=0) + holes.mean(axis=0)
        miss = max(float(np.min(np.linalg.norm(holes - leg, axis=1))) for leg in moved)
        taken = {int(np.argmin(np.linalg.norm(holes - leg, axis=1))) for leg in moved}
        if len(taken) == len(holes) and (best is None or miss < best[0] - 1e-6):
            best = (miss, turn, rot, legs.mean(axis=0))
    if best is None or best[0] > LEG_MISS_MM:
        return None, (f"the model's legs do not reach the part's holes: the nearest fit leaves a leg "
                      f"{best[0]:.1f} mm from its hole" if best else "no quarter turn puts one leg in each hole")
    miss, turn, rot, centre = best
    m = np.eye(4)
    m[:2, :2] = rot
    m[:2, 3] = -rot @ centre                           # the middle of the legs goes to the middle of the holes: the origin
    mesh.apply_transform(m)
    body = mesh.vertices[mesh.vertices[:, 2] > 0.2]
    lo, hi = body.min(axis=0), body.max(axis=0)
    return mesh, {"unit": unit, "scale": UNITS[unit], "turned_deg": turn, "leg_miss_mm": round(miss, 2), "legs": len(legs),
                  "rect_mm": [round(float(v), 2) for v in (lo[0], lo[1], hi[0], hi[1])], "height_mm": round(float(hi[2]), 2),
                  "datasheet_mm": box}


def load_step(path):
    """A STEP file as a trimesh, in the file's own units."""
    import trimesh
    from build123d import export_stl, import_step
    shape = import_step(str(path))
    with tempfile.TemporaryDirectory(prefix="gf-model-") as tmp:
        out = Path(tmp) / "m.stl"
        export_stl(shape, str(out), tolerance=0.05, angular_tolerance=0.3)
        return trimesh.load(str(out), force="mesh")


def download(url, to):
    if not url.startswith(ALLOWED):
        raise ValueError(f"{url} is not from a library on the allowed list")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "gadgetforge"}), timeout=60) as r:
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or not data.lstrip().startswith(b"ISO-10303-21"):
        raise ValueError("what came back is not a STEP file, or is too large")
    Path(to).write_bytes(data)
    return len(data)


def fetch(part_id, part, url=None, step_file=None):
    """Fetch (or read) one part's STEP file, fit it to the part's holes and save it. -> its record, or {refused: why}."""
    url = url or sources().get(part_id)
    DIR.mkdir(parents=True, exist_ok=True)
    all_ = records()
    try:
        with tempfile.TemporaryDirectory(prefix="gf-step-") as tmp:
            src = Path(step_file) if step_file else Path(tmp) / "part.step"
            if not step_file:
                if not url:
                    return {"partId": part_id, "refused": "no model is listed for this part"}
                download(url, src)
            mesh, rec = fit(load_step(src), part)
            if mesh is None:
                out = {"partId": part_id, "refused": rec, "source": url}
                all_.pop(part_id, None)
            else:
                (DIR / f"{part_id}.step").write_bytes(src.read_bytes())
                mesh.export(str(DIR / f"{part_id}.stl"))
                out = {"partId": part_id, "file": f"{part_id}.stl", "step": f"{part_id}.step", "source": url, **rec}
                all_[part_id] = out
    except Exception as e:
        out = {"partId": part_id, "refused": f"{type(e).__name__}: {e}"[:300], "source": url}
    (DIR / "models.json").write_text(json.dumps(all_, indent=1, sort_keys=True))
    return out


def fetch_all(only=None):
    from .tray import bench_parts
    cat = bench_parts()
    return [fetch(pid, cat[pid]) for pid in sources() if pid in cat and (not only or pid in only)]


if __name__ == "__main__":
    for r in fetch_all(set(sys.argv[1:])):
        print(r["partId"], "refused: " + r["refused"] if r.get("refused") else
              f"fitted: {r['unit']}, turned {r['turned_deg']} deg, legs within {r['leg_miss_mm']} mm of their holes, "
              f"body {r['rect_mm']} x {r['height_mm']} mm high (datasheet {r['datasheet_mm']})")
