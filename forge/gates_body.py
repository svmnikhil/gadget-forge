"""The body gate: Archie's. Gates are code. The model never grades itself. Returns (passed, output, input_paths).

Archie models the printed body in Solidcraft and hands in the saved design and one mesh per printed piece. The
code rebuilds the design from its own feature list and holds the meshes to it, so a mesh that does not come from
the design is refused. It checks what can be measured from the files: closed solids, the printer bed, room for
the breadboard, a shell and not a block, an opening for everything a person meets. What it cannot measure is
recorded as not checked.
"""
import json
import tempfile
from pathlib import Path

from .gates_common import _thresholds

MEETS = ("display", "light", "sense_light", "press", "knob")     # catalogue interface kinds a person sees or touches


def needs_opening(design, cat):
    """{ref: why} for every part of the wiring a person meets, plus the board's USB socket."""
    need = {"U1": "the USB cable that powers it"}
    for p in design.get("parts", []):
        kind = ((cat.get(p["partId"]) or {}).get("interface") or {}).get("kind")
        if kind in MEETS:
            need[p["ref"]] = {"display": "a person reads it", "light": "its light must be seen", "sense_light": "light must reach it",
                              "press": "a finger presses it", "knob": "a hand turns it"}[kind]
    return need


def gate_body(design_dir, printer=None):
    import trimesh
    from . import bench, solidcraft
    from .tray import printers
    t = {"clearance_mm": 1.0, "max_fill": 0.6, "rebuild_tol": 0.01, **(_thresholds("body_bench") or {})}
    d = Path(design_dir) / "phase-6"
    decl_file, design_file = d / "body.json", Path(design_dir) / "phase-5" / "design.json"
    files = [decl_file, design_file]
    if not decl_file.exists() or not design_file.exists():
        return False, "missing body.json or the verified wiring it is built around", files
    decl, design = json.loads(decl_file.read_text()), json.loads(design_file.read_text())
    _board, breadboard, cat = bench.load_board(design.get("boardId", "board-nano"), design.get("breadboardId", "bb-830"))
    printer = printer or printers().get(decl.get("printerId")) or printers()["generic-220"]
    source = d / decl["source"]
    files += [source] + [d / p["file"] for p in decl["pieces"]]
    checks, not_checked, meshes = [], [], {}

    def check(cid, title, problems, ok_detail):
        checks.append({"id": cid, "title": title, "ok": not problems, "detail": "; ".join(problems) or ok_detail})

    # every piece is a closed solid
    bad = []
    for p in decl["pieces"]:
        f = d / p["file"]
        if not f.exists() or f.stat().st_size < 200:
            bad.append(f"{p['name']}: {p['file']} is missing or empty")
            continue
        m = trimesh.load(str(f), force="mesh")
        if not m.is_watertight or m.volume <= 0:
            bad.append(f"{p['name']}: the mesh is not a closed solid")
        else:
            meshes[p["name"]] = m
    check("closed", "Every printed piece is a closed solid", bad, f"{len(meshes)} piece(s)")

    # the meshes come from the design file
    if not source.exists():
        check("source", "The pieces come from the saved design", [f"{decl['source']} is missing"], "")
    elif not solidcraft.cli():
        not_checked.append("that the pieces come from the saved design: Solidcraft is not installed, so the design was not rebuilt")
    elif meshes and len(meshes) == len(decl["pieces"]):
        with tempfile.TemporaryDirectory(prefix="gf-body-") as tmp:
            ok, log = solidcraft.rebuild(source, Path(tmp) / "rebuilt.stl")
            if not ok:
                check("source", "The saved design rebuilds from its own features", [f"it does not rebuild: {log[-300:]}"], "")
            else:
                rebuilt = trimesh.load(str(Path(tmp) / "rebuilt.stl"), force="mesh")
                handed = sum(m.volume for m in meshes.values())
                off = abs(rebuilt.volume - handed) / max(rebuilt.volume, 1e-9)
                check("source", "The pieces come from the saved design",
                      [f"the design rebuilds to {rebuilt.volume / 1000:.1f} cm3 but the pieces handed in total {handed / 1000:.1f} cm3"]
                      if off > t["rebuild_tol"] else [], f"rebuilt to {rebuilt.volume / 1000:.1f} cm3, the same as the pieces")

    if meshes:
        # each piece fits the printer
        bed = sorted(printer["bed_mm"])
        over = [f"{n}: {' x '.join(f'{e:.0f}' for e in m.extents)} mm" for n, m in meshes.items()
                if any(e > b for e, b in zip(sorted(m.extents), bed))]
        check("bed", f"Every piece fits the {printer['name']} bed", over, f"bed {' x '.join(str(b) for b in printer['bed_mm'])} mm")

        # the breadboard goes in
        need = sorted([breadboard["dims"]["l"] + 2 * t["clearance_mm"], breadboard["dims"]["d"] + 2 * t["clearance_mm"]], reverse=True)
        biggest = max(meshes.values(), key=lambda m: m.extents[0] * m.extents[1] * m.extents[2])
        have = sorted(biggest.extents, reverse=True)[:2]
        check("holds", "The body is large enough for the breadboard",
              [f"the largest piece is {have[0]:.0f} x {have[1]:.0f} mm across; the breadboard with clearance needs {need[0]:.0f} x {need[1]:.0f} mm"]
              if have[0] < need[0] or have[1] < need[1] else [], f"{have[0]:.0f} x {have[1]:.0f} mm for a {need[0]:.0f} x {need[1]:.0f} mm need")

        # a shell, not a block
        material = sum(m.volume for m in meshes.values())
        box = biggest.extents[0] * biggest.extents[1] * biggest.extents[2]
        fill = material / box
        check("hollow", "The body is a shell with room inside, not a block",
              [f"plastic fills {fill:.0%} of the body's outer box; at most {t['max_fill']:.0%} leaves room for the parts"] if fill > t["max_fill"] else [],
              f"plastic fills {fill:.0%} of the outer box, {material / 1000:.0f} cm3 to print")

    # the breadboard's seat is the breadboard's size and lies inside the body
    seat, problems = decl.get("breadboard_seat"), []
    bbox3 = (breadboard.get("mech") or {}).get("bbox")
    if not seat:
        problems.append("the body does not say where the breadboard sits (breadboard_seat)")
    elif meshes and bbox3:
        from .session import AXES
        lo, hi = seat["min_mm"], seat["max_mm"]
        size = [hi[i] - lo[i] for i in range(3)]
        top, usb = AXES.get(seat["top_faces"]), AXES.get(seat["usb_end"])
        if not top or not usb:
            problems.append("top_faces and usb_end must each be one of +x, -x, +y, -y, +z, -z")
        elif any(a and b for a, b in zip(top, usb)):
            problems.append("top_faces and usb_end point along the same line; the USB end is along the breadboard's length, the top is at right angles to it")
        else:
            along, up = [abs(v) for v in usb].index(1), [abs(v) for v in top].index(1)
            across = 3 - along - up
            for name, got, want in (("length", size[along], bbox3[0]), ("width", size[across], bbox3[1]), ("thickness", size[up], bbox3[2])):
                if abs(got - want) > 3:
                    problems.append(f"the seat's {name} is {got:.1f} mm; the breadboard's is {want:.1f} mm")
        allb = [m.bounds for m in meshes.values()]
        blo = [min(b[0][i] for b in allb) for i in range(3)]
        bhi = [max(b[1][i] for b in allb) for i in range(3)]
        out = [f"{'xyz'[i]} {lo[i]:.1f} to {hi[i]:.1f} mm against the body's {blo[i]:.1f} to {bhi[i]:.1f} mm"
               for i in range(3) if lo[i] < blo[i] - 0.5 or hi[i] > bhi[i] + 0.5]
        if out:
            problems.append("the seat reaches outside the body: " + "; ".join(out))
    check("seat", "The breadboard's place in the body is stated, the right size and inside it", problems,
          "seat matches the breadboard and lies inside the body")

    # everything a person meets has an opening
    need = needs_opening(design, cat)
    given = {o["for_ref"].split()[0].rstrip(".,:") for o in decl.get("openings", [])}
    names = {p["name"] for p in decl["pieces"]}
    miss = [f"{ref} has no opening ({why})" for ref, why in need.items() if ref not in given]
    miss += [f"the opening for {o['for_ref']} is in '{o['piece']}', which is not one of the pieces" for o in decl.get("openings", []) if o["piece"] not in names]
    check("openings", "Everything a person meets has an opening", miss, f"{len(need)} needed, {len(decl.get('openings', []))} given")

    not_checked += ["that each opening lines up with its part: the code checks only that an opening is declared",
                    "wall thickness, and whether the pieces print without supports",
                    "fit and feel: needs a real print"]
    (d / "checks.json").write_text(json.dumps({"checks": checks, "not_checked": not_checked}, indent=1))
    files.append(d / "checks.json")
    bad = [c for c in checks if not c["ok"]]
    if bad:
        return False, "; ".join(f"{c['title']}: {c['detail']}" for c in bad)[:900], files
    return True, (f"ok: {len(checks)} checks passed on {len(decl['pieces'])} printed piece(s). "
                  f"Not proven: {'; '.join(not_checked)}.")[:900], files
