"""The mechanical gates. Gates are code. The model never grades itself. Each returns (passed, output, input_paths)."""
import json
from pathlib import Path

from .gates_common import _thresholds
from .plan import load_catalogue


def gate_mechanical(design_dir):
    """Enclosure parameters must fit the verified BOM; the STL on disk must be a closed solid that
    matches those parameters."""
    from . import mech
    t = _thresholds("mechanical_fit")
    d = Path(design_dir) / "phase-6"
    pfile, stl = d / "enclosure.json", d / "enclosure.stl"
    paths = [pfile, stl]
    if not pfile.exists() or not stl.exists():
        return False, "missing enclosure.json or enclosure.stl", paths
    p = json.loads(pfile.read_text())
    bom_file = Path(design_dir) / "phase-5" / "bom.json"
    bom = json.loads(bom_file.read_text()) if bom_file.exists() else []
    if "main" in p:                                        # general form: main body + features
        try:
            problems, size, nparts = mech.check_general(p, bom, load_catalogue(), t)
            expect = sum(len(ts) for _, ts in mech.solids(p))
        except Exception as e:
            return False, f"enclosure.json is not a valid design: {type(e).__name__}: {e}", paths
        tris = mech.read_stl(stl)
        if len(tris) != expect:
            problems.append("STL does not match enclosure.json")
        ok = (f"ok: {p['main']['kind']} body + {len(p.get('features', []))} features, holds {nparts} parts, "
              f"wall {p['main']['wall_mm']} mm, {size[0]} x {size[1]} x {size[2]} mm, all solids closed")
        return (not problems), ("; ".join(problems) or ok), paths
    need = mech.requirements(bom, load_catalogue())
    problems, total = mech.check(p, need, t)
    tris = mech.read_stl(stl)
    if not mech.watertight(tris):
        problems.append("STL is not a closed solid")
    if len(tris) != len(mech.triangles(p)):
        problems.append("STL does not match enclosure.json")
    ok = (f"ok: holds {len(need['parts'])} parts, wall {p['wall_mm']} mm, {total} mm long, "
          f"closed solid ({len(tris)} triangles)")
    return (not problems), ("; ".join(problems) or ok), paths


def gate_mechanical_bench(design_dir):
    """The hinged cover: rebuild it from cover.json and hold it to the engineering checks."""
    from . import cover
    from .tray import bench_parts, printers
    t = _thresholds("mechanical_bench")
    d = Path(design_dir) / "phase-6"
    files = [d / "cover.json", d / "cover.stl", d / "print.md"]
    conn_file = Path(design_dir) / "phase-5" / "connections.json"
    if not files[0].exists() or not conn_file.exists():
        return False, "missing cover.json or the electrical connections it covers", files
    meta = json.loads(files[0].read_text())
    conn = json.loads(conn_file.read_text())
    cat = bench_parts()
    printer = printers().get(meta.get("printerId")) or printers()["generic-220"]
    try:
        rebuilt = {k: v for k, v in meta.items() if k not in ("size_mm", "cover_knuckles_x", "volume_cm3")}
        spec, tray_solid = cover.tray_context(conn, cat, printer)
        solid = cover.build(rebuilt, spec, conn)
        checks = cover.check(rebuilt, solid, spec, tray_solid, conn, cat, printer, t)
    except Exception as e:
        return False, f"cover.json does not rebuild: {type(e).__name__}: {e}"[:600], files
    if not files[1].exists() or files[1].stat().st_size < 1000:
        checks.append({"id": "stl", "title": "The printable file exists", "ok": False, "detail": "cover.stl is missing or empty"})
    elif abs(solid.volume / 1000 - meta.get("volume_cm3", -1)) > max(0.5, solid.volume / 100000):
        checks.append({"id": "stl", "title": "The printable file matches the design", "ok": False,
                       "detail": f"rebuilt volume {solid.volume / 1000:.1f} cm3 differs from the recorded {meta.get('volume_cm3')} cm3"})
    bad = [c for c in checks if not c["ok"]]
    if bad:
        return False, "; ".join(f"{c['title']}: {c['detail']}" for c in bad)[:900], files
    s = rebuilt["size_mm"]
    ok = (f"ok: cover {s[0]} x {s[1]} x {s[2]} mm on {rebuilt['trayPieceId']} (route: {meta.get('route')}), "
          f"{checks[1]['detail']}, hinge and bed checks clean. Not load-tested; fit needs a real print")
    return True, ok, files
