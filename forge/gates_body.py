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

from .gates_common import _thresholds, advice, settle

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
                if abs(got - want) > 1.5:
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

    # the finished size against the spec's limit, in the product frame (z up, -y towards the person)
    spec_file = Path(design_dir) / "phase-1" / "goalspec.json"
    limit = (json.loads(spec_file.read_text()).get("size_limit_mm") if spec_file.exists() else None)
    if limit and meshes:
        allb = [m.bounds for m in meshes.values()]
        size = [max(b[1][i] for b in allb) - min(b[0][i] for b in allb) for i in range(3)]
        over = [f"{n} {got:.0f} mm against {lim:.0f}" for n, got, lim in zip(("width", "depth", "height"), size, limit) if got > lim + 1]
        check("size", "The finished gadget is within the spec's size limit", over,
              f"{size[0]:.0f} x {size[1]:.0f} x {size[2]:.0f} mm within {' x '.join(f'{v:.0f}' for v in limit)}")

    # what a person meets can be seen or reached through the body, and faces where the person is. Judged on the
    # meshes themselves: from each feature, straight out along the way it faces, nothing printed may be in the way
    from . import bench, choices as _choices
    from .tray import bench_parts
    import numpy as np
    conn_file = Path(design_dir) / "phase-5" / "connections.json"
    clear, unanchored, a_bad, s_bad = [], [], [], []
    looked_at, sight_bad, sight_ok = [], [], []
    from . import skills as _skills
    have = _skills.facts(design_dir)
    hand_bad, hand_ok, wrap_bad, wrap_ok, wrap_skipped = [], "", [], "", None
    from . import choices as _choices
    wall, wall_bad, wall_ok = _choices.setting(design_dir, "wall") or "solid", [], ""
    if seat and meshes and conn_file.exists():
        conn = bench.dimension(json.loads(conn_file.read_text()), bench_parts())
        tf = bench.to_product(conn, seat)
        if not tf:
            a_bad.append("the seat's directions cannot place the breadboard")
        else:
            point, direction = tf
            body = trimesh.util.concatenate(list(meshes.values()))
            is_cap = lambda p: any(w in (p["name"] + " " + p.get("purpose", "")).lower() for w in ("cap", "plunger", "key"))
            capnames = {p["name"] for p in decl["pieces"] if is_cap(p)}
            caps = [m for k, m in meshes.items() if k in capnames]
            rest = [m for k, m in meshes.items() if k not in capnames]
            shell_of = trimesh.util.concatenate(rest) if rest else body
            seen = _choices.setting(design_dir, "seen_from")
            want = {"front": {"-y"}, "above": {"+z"}, "side": {"+x", "-x"}}.get(seen)
            for ft in conn.get("features") or []:
                faces, name = direction(ft["faces"]), f"{ft['ref']} {ft['what']}"
                if ft["kind"] in ("display", "light") and want and faces not in want:
                    a_bad.append(f"{name} faces {faces}, but the user sees it from the {seen}: turn the breadboard in its seat")
                    continue
                n = np.array(bench.AXIS[faces], float)
                u, v = (np.array(bench.AXIS[direction(ax)], float) for ax in ft["axes"])
                c = np.array(point(ft["center_mm"]), float)
                hw, hh = ft["size_mm"][0] / 2 - 0.3, ft["size_mm"][1] / 2 - 0.3
                if ft["kind"] == "sound":
                    # a buzzer is heard, not seen: it stays behind the wall, and the wall in front of it has a vent
                    grid = [c + n * 0.3 + u * hw * i / 3 + v * hh * j / 3 for i in range(-3, 4) for j in range(-3, 4)]
                    out = ~body.ray.intersects_any(np.array(grid), np.array([n] * len(grid)))
                    share = float(out.mean())
                    if share == 0:
                        a_bad.append(f"{name} is sealed in: no line from it out along {faces} leaves the body. Cut a vent of "
                                     f"small holes or slots in the wall in front of it (it sits at {[round(x, 1) for x in c]})")
                    elif share > VENT_MAX and wall == "solid":
                        a_bad.append(f"{name} is on show: {share:.0%} of it is open to the outside along {faces}. It is heard, "
                                     f"not seen: keep the wall over it and cut a vent of small holes or slots, at most {VENT_MAX:.0%} open")
                    else:
                        clear.append(f"{name} (behind a vent, {share:.0%} open)")
                    continue
                starts = [c + n * 0.3 + u * i * hw + v * j * hh for i in (-1, 0, 1) for j in (-1, 0, 1)]
                pressed = ft["kind"] in ("press", "knob")
                shell = shell_of if pressed else body           # a printed cap may stand in a button's hole; nothing else may
                hits = shell.ray.intersects_any(np.array(starts), np.array([n] * len(starts)))
                if hits.any():
                    a_bad.append(f"{name} is covered: {int(hits.sum())} of {len(starts)} lines from it out along {faces} hit "
                                 f"the body (it sits at {[round(x, 1) for x in c]} in your model)")
                    continue
                if ft["kind"] in ("display", "light"):
                    looked_at.append((name, c, n, u, v, hw if ft["kind"] == "display" else 0.0, hh if ft["kind"] == "display" else 0.0))
                if pressed:
                    why = reach_problem(shell_of, caps, c, n, u, v, hw, hh)
                    if why:
                        a_bad.append(f"a finger cannot press {name}: {why}")
                        continue
                clear.append(name)
            unanchored = [p["ref"] for p in conn["parts"] if p.get("position_unknown")]

            allb = [m.bounds for m in meshes.values()]
            blo = [min(b[0][i] for b in allb) for i in range(3)]
            bhi = [max(b[1][i] for b in allb) for i in range(3)]
            # controls sit where the hand is: judged on where each button ends up in the finished body
            named = button_names(design)
            presses = [(ft, np.array(point(ft["center_mm"]), float), direction(ft["faces"])) for ft in conn.get("features") or []
                       if ft["kind"] in ("press", "knob")]
            from . import ergo
            spec_ = json.loads(spec_file.read_text()) if spec_file.exists() else {}
            use = ergo.use_model(spec_, have, sorted(set(named.values())))
            scored = ergo.judge(ergo.things_in_product(conn, named, point, direction), (blo, bhi), direction("+z"), direction("-x"), use)
            hand_bad, hand_ok = control_problems(presses, named, scored)

            # what a person looks at is seen whole from where their eyes are, not only from square on
            for name, c, n, u, v, hw, hh in looked_at:
                why = sight_problem(body, c, n, u, v, hw, hh, ergo.eye_lines(use["grip"], seen, n, u, v), bhi, blo)
                (sight_bad if why else sight_ok).append(f"{name}: {why}" if why else name)

            # the walls are the kind the user chose: how much of the build shows through them, measured
            shows = build_shows(body, conn, point, blo, bhi, used=used_openings(conn, point, direction))
            if shows:
                said = ", ".join(f"{k} {v:.0%}" for k, v in shows.items())
                why = wall_problem(wall, shows)
                if why:
                    wall_bad.append(f"the user chose {WALL_NAME[wall]}: {why} This body shows, of the build from each side: {said}. {WALL_FIX[wall]}")
                wall_ok = f"{WALL_NAME[wall]}; of the build, each side shows: {said}"

            # the body is shaped around what is in it: its outer size against the build's own size
            if "handheld" in have:
                cables = [p["ref"] for p in conn["parts"] if p.get("on_cable") and p.get("cable") != "its own leads"]   # a bay is a fixed place
                if cables:
                    wrap_skipped = f"how closely the body wraps the build: {', '.join(cables)} hang on a cable and have no fixed place"
                else:
                    clo, chi = contents_box(conn)
                    corners = np.array([point([x, y, z]) for x in (clo[0], chi[0]) for y in (clo[1], chi[1]) for z in (clo[2], chi[2])]
                                       + [[b[k][0], b[k][1], b[k][2]] for b in decl.get("bays") or [] for k in ("min_mm", "max_mm")])
                    need3 = corners.max(axis=0) - corners.min(axis=0)
                    for i, axis in enumerate(("width (x)", "depth (y)", "height (z)")):
                        got, most = bhi[i] - blo[i], need3[i] + 2 * t.get("wrap_mm", WRAP_MM)
                        if got > most + 0.5:
                            wrap_bad.append(f"{axis} is {got:.0f} mm; the build with its wires is {need3[i]:.0f} mm there, so at most {most:.0f} mm")
                    wrap_ok = (f"{' x '.join(f'{bhi[i] - blo[i]:.0f}' for i in range(3))} mm around a build of "
                               f"{' x '.join(f'{v:.0f}' for v in need3)} mm")

            # the breadboard's space, and each module's space over it, are empty in the model
            L, Wd, T = conn["breadboard"]["size_mm"]
            boxes = [("the breadboard", [0.8, 0.8, 0.8], [L - 0.8, Wd - 0.8, T - 0.8])]
            boxes += [(f"{p['ref']}", [x + 0.5 for x in p["outline_mm"]["min"]], [x - 0.5 for x in p["outline_mm"]["max"]])
                      for p in conn["parts"] if p.get("outline_mm")]
            hull = body.convex_hull
            # a part on its own leads sits where Archie's bay says: the bay is in the model's own frame already
            bays = {b.get("ref"): b for b in decl.get("bays") or []}
            for p in [p for p in conn["parts"] if p.get("cable") == "its own leads"]:
                b = bays.get(p["ref"])
                if not b:
                    s_bad.append(f"{p['ref']} ({p['name']}) hangs on its leads and has no bay: give it one in `bays`")
                    continue
                size = sorted(b["max_mm"][i] - b["min_mm"][i] for i in range(3))
                need = sorted(v for v in (p.get("size_mm") or []) if v)
                if len(need) == 3 and any(s < n - 0.5 for s, n in zip(size, need)):
                    s_bad.append(f"{p['ref']}'s bay is {' x '.join(f'{v:.0f}' for v in size)} mm; the part is {' x '.join(f'{v:.0f}' for v in need)} mm")
                    continue
                lo_, hi_ = [v + 0.5 for v in b["min_mm"]], [v - 0.5 for v in b["max_mm"]]
                grid = np.array([[lo_[0] + (hi_[0] - lo_[0]) * i / 4, lo_[1] + (hi_[1] - lo_[1]) * j / 4, lo_[2] + (hi_[2] - lo_[2]) * k / 2]
                                 for i in range(5) for j in range(5) for k in range(3)])
                if body.contains(grid).any():
                    s_bad.append(f"the body's plastic fills part of {p['ref']}'s bay ({int(body.contains(grid).sum())} of {len(grid)} points)")
                if (~hull.contains(grid)).any():
                    s_bad.append(f"{p['ref']}'s bay reaches outside the body ({int((~hull.contains(grid)).sum())} of {len(grid)} points)")
            for what, lo, hi in boxes:
                grid = np.array([[lo[0] + (hi[0] - lo[0]) * i / 4, lo[1] + (hi[1] - lo[1]) * j / 4, lo[2] + (hi[2] - lo[2]) * k / 2]
                                 for i in range(5) for j in range(5) for k in range(3)])
                pts = np.array([point(list(q)) for q in grid])
                inside = body.contains(pts)
                if inside.any():
                    s_bad.append(f"the body's plastic fills part of the space {what} takes ({int(inside.sum())} of {len(grid)} points)")
                out = ~hull.contains(pts)
                if out.any():                       # empty is not enough: it must also be inside the body, not poking out of it
                    far = pts[out]
                    s_bad.append(f"{what} reaches outside the body ({int(out.sum())} of {len(grid)} points), e.g. at "
                                 f"{[round(float(v), 1) for v in far[0]]} in your model")
    check("room", "The breadboard and every module fit inside the body", s_bad, "their space is inside the body and empty")
    if looked_at:
        check("sight", "A screen or light is seen whole from where the person's eyes are", sight_bad, ", ".join(sight_ok))
    check("anchors", "What a person meets can be seen or reached through the body, facing them", a_bad,
          f"{len(clear)} clear: {', '.join(clear)}" if clear else "nothing a person meets has a known position")
    if "has_press" in have or "has_knob" in have:
        check("controls", "Every control is where the hand that uses it already is", hand_bad, hand_ok or "nothing to place")
    if wall_bad or wall_ok:
        check("wall", "The walls are the kind the user chose", wall_bad, wall_ok)
    if "handheld" in have and not wrap_skipped and (wrap_bad or wrap_ok):
        check("wrap", "The body is shaped closely around what is inside it", wrap_bad, wrap_ok)
    if wrap_skipped:
        not_checked.append(wrap_skipped)
    if unanchored:
        not_checked.append(f"where {', '.join(unanchored)} sit behind their openings: no drawing or model of the part gives the position")

    # everything a person meets has an opening
    need = needs_opening(design, cat)
    given = {o["for_ref"].split()[0].rstrip(".,:") for o in decl.get("openings", [])}
    names = {p["name"] for p in decl["pieces"]}
    miss = [f"{ref} has no opening ({why})" for ref, why in need.items() if ref not in given]
    miss += [f"the opening for {o['for_ref']} is in '{o['piece']}', which is not one of the pieces" for o in decl.get("openings", []) if o["piece"] not in names]
    check("openings", "Everything a person meets has an opening", miss, f"{len(need)} needed, {len(decl.get('openings', []))} given")

    not_checked += ["wall thickness, and whether the pieces print without supports",
                    "fit and feel: needs a real print"]
    bad = settle("body_bench", checks)
    (d / "checks.json").write_text(json.dumps({"checks": checks, "not_checked": not_checked}, indent=1))
    files.append(d / "checks.json")
    if bad:
        return False, "; ".join(f"{c['title']}: {c['detail']}" for c in bad)[:900], files
    return True, (f"ok: {len(checks)} checks passed on {len(decl['pieces'])} printed piece(s). "
                  f"Not proven: {'; '.join(not_checked)}."[:900] + advice(checks))[:1400], files


# How much of the build can be seen from outside, as a share of straight lines from each side and from above that
# reach it without meeting plastic. Solid walls show only what is used; a grid shows the build through a lattice
# that is still a wall; a frame is mostly air.
SOLID_MAX, GRID = 0.25, (0.20, 0.75)       # per side: a solid wall shows at most this; a lattice shows between these
FRAME_MIN, OPEN_SIDES = 0.60, 3            # a frame's open sides show at least this; how many of the five sides must be the chosen kind


def wall_problem(wall, shows):
    """Why these walls are not the kind chosen, or None. `shows` is {side: share of the build seen from it}."""
    if wall == "solid":
        bad = [k for k, v in shows.items() if v > SOLID_MAX]
        return f"each side shows at most {SOLID_MAX:.0%} of the build, and the {', '.join(bad)} shows more." if bad else None
    if wall == "grid":
        lattice = [k for k, v in shows.items() if GRID[0] <= v <= GRID[1]]
        gone = [k for k, v in shows.items() if v > GRID[1]]
        if gone:
            return f"a lattice is still a wall, and the {', '.join(gone)} is more than {GRID[1]:.0%} open."
        return (None if len(lattice) >= OPEN_SIDES else
                f"at least {OPEN_SIDES} of the five sides are lattice ({GRID[0]:.0%} to {GRID[1]:.0%} open), and only {len(lattice)} are.")
    opened = [k for k, v in shows.items() if v >= FRAME_MIN]
    return (None if len(opened) >= OPEN_SIDES else
            f"at least {OPEN_SIDES} of the five sides are open ({FRAME_MIN:.0%} or more), and only {len(opened)} are.")


WALL_NAME = {"solid": "solid walls", "grid": "grid walls", "frame": "a frame only"}
WALL_FIX = {"solid": "Close the walls: leave openings only for what a person sees, presses or plugs in.",
            "grid": "Make the walls a lattice: regular openings 3 to 8 mm across with ribs between them, on the sides and the top, "
                    "but keep them walls (under 60% open).",
            "frame": "Cut the walls away to a frame: a base that holds the breadboard, corner posts and rails, and only the "
                     "panels that carry a screen, button caps or the cable's opening."}


USED = ("display", "light", "sense_light", "press", "knob", "usb")   # what a person sees, presses or plugs in: its opening is not lattice
OPENING_MARGIN_MM = 2.0


def used_openings(conn, point, direction):
    """[(side axis, sign, centre, half size)] in the product's frame: the place in front of each thing a person uses, on
    the side it faces. Its opening belongs to it, whatever the walls are."""
    out = []
    for ft in conn.get("features") or []:
        if ft["kind"] in USED:
            d = direction(ft["faces"])
            out.append(("xyz".index(d[1]), 1 if d[0] == "+" else -1, point(ft["center_mm"]), max(ft["size_mm"][:2]) / 2 + OPENING_MARGIN_MM))
    have = {ft["ref"] for ft in conn.get("features") or []}
    for p in conn["parts"]:                       # a screen module with no drawing: its whole outline, facing up off the breadboard
        if p.get("meets_a_person") in USED and p["ref"] not in have and p.get("outline_mm"):
            a, b = p["outline_mm"]["min"], p["outline_mm"]["max"]
            d = direction("+z")
            out.append(("xyz".index(d[1]), 1 if d[0] == "+" else -1, point([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, b[2]]),
                        max(b[0] - a[0], b[1] - a[1]) / 2 + OPENING_MARGIN_MM))
    return out


def build_shows(body, conn, point, blo, bhi, n=12, used=()):
    """{side: share} of the build seen from outside, from each of the four sides and from above (not from beneath):
    of n x n straight lines aimed at the build's own space from outside, the share that reach it before any plastic.
    Lines through the opening in front of something a person uses (`used`, from used_openings) are not counted."""
    import numpy as np
    lo, hi = contents_box(conn)
    pts = np.array([point([x, y, z]) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    clo, chi = pts.min(axis=0), pts.max(axis=0)
    out = {}
    for name, a, s in (("left", 0, -1), ("right", 0, 1), ("front", 1, -1), ("back", 1, 1), ("top", 2, 1)):
        b, c = [i for i in range(3) if i != a]
        start = (bhi[a] + 5.0) if s > 0 else (blo[a] - 5.0)
        reach = abs(start - (chi[a] if s > 0 else clo[a]))          # how far a line travels before it meets the build's space
        origins = []
        for i in range(n):
            for j in range(n):
                p = [0.0, 0.0, 0.0]
                p[a] = start
                p[b] = clo[b] + (chi[b] - clo[b]) * (i + 0.5) / n
                p[c] = clo[c] + (chi[c] - clo[c]) * (j + 0.5) / n
                origins.append(p)
        d = [0.0, 0.0, 0.0]
        d[a] = -float(s)
        mine = [(c_, h) for ax, sg, c_, h in used if ax == a and sg == s]
        origins = [o for o in origins if not any(abs(o[b] - c_[b]) <= h and abs(o[c] - c_[c]) <= h for c_, h in mine)]
        if len(origins) < n * n // 4:            # this side is mostly the things a person uses: nothing left to judge
            continue
        origins = np.array(origins)
        locs, rays, _ = body.ray.intersects_location(origins, np.array([d] * len(origins)), multiple_hits=False)
        blocked = {int(r) for r, p in zip(rays, locs) if abs(p[a] - start) < reach - 0.05}
        out[name] = 1 - len(blocked) / len(origins)
    return out


VENT_MAX = 0.5          # a vent leaves at least half the wall in front of a buzzer: more than that is a hole, not a vent
WRAP_MM = 6.0           # held in the hand: wall, clearance and a rounded edge on each side of the build, no more
APART_MM = 10.0         # two controls nearer than this, centre to centre, are pressed together by one fingertip
WIRES_MM = 15.0         # jumper wires stand this far above the breadboard


def button_names(design):
    """{part ref: the name the scenarios press it by}, through the net that joins the part to its pull-up pin."""
    out = {}
    for m in design.get("pin_modes", []):
        if m.get("reads") and m.get("mode") == "din_pullup":
            for net in design.get("nets", []):
                if f"U1.{m['pin']}" in net["pins"]:
                    for pin in net["pins"]:
                        if not pin.startswith("U1."):
                            out[pin.split(".")[0]] = m["reads"]
    return out


def contents_box(conn):
    """The space the build takes, in the breadboard's frame: the breadboard, every part at its real size, the dev
    board, and the jumper wires standing over it. -> (low corner, high corner)."""
    L, Wd, T = conn["breadboard"]["size_mm"]
    lo, hi = [0.0, 0.0, 0.0], [L, Wd, T + WIRES_MM]
    for p in conn["parts"]:
        if p.get("outline_mm"):
            a, b = p["outline_mm"]["min"], p["outline_mm"]["max"]
        elif p.get("size_mm") and not p.get("on_cable"):
            sx, sy, sz = p["size_mm"]
            a = [p["at_mm"][0] - sx / 2, p["at_mm"][1] - sy / 2, T]
            b = [p["at_mm"][0] + sx / 2, p["at_mm"][1] + sy / 2, T + (sz or 0)]
        else:
            continue
        lo, hi = [min(x, y) for x, y in zip(lo, a)], [max(x, y) for x, y in zip(hi, b)]
    for ft in conn.get("features") or []:
        if ft["kind"] == "usb":                       # the dev board's socket end
            lo[0], hi[2] = min(lo[0], ft["center_mm"][0] - 1.0), max(hi[2], ft["center_mm"][2] + ft["size_mm"][1] / 2)
    return lo, hi


def control_problems(presses, named, scored):
    """What is wrong with where the controls ended up on the finished body. `presses` is [(feature, centre in the
    product's frame, the way it faces)]; `scored` is ergo.judge of the same body: each control's strain for the digit
    that works it. -> (problems, a line for when there are none)."""
    import numpy as np
    from .ergo import OUT_OF_REACH
    bad, notes = [], []
    up_of = {"+z": 1, "-y": 2}                       # on a top face 'up' is away from the person; on the front it is z
    at = {}
    for ft, c, faces in presses:
        name = named.get(ft["ref"], ft["ref"])
        at[name] = (c, faces)
        got = scored["controls"].get(name)
        if got and got["strain"] >= OUT_OF_REACH:
            bad.append(f"{ft['ref']} ('{name}') is {got['mm']:.0f} mm from where the {got['by'].replace('_', ' ')} starts: out of "
                       f"reach as the spec says it is used. Move it with forge_layout, turn the breadboard in its seat, or "
                       f"bring the grip to it")
        elif got:
            notes.append(f"{ft['ref']} {got['mm']:.0f} mm from the {got['by'].replace('_', ' ')}" + (" (a stretch)" if got["strain"] else ""))
    items = list(at.items())
    for i, (a, (ca, _)) in enumerate(items):
        for b, (cb, _) in items[i + 1:]:
            gap = float(np.linalg.norm(ca - cb))
            if gap < APART_MM:
                bad.append(f"'{a}' and '{b}' are {gap:.0f} mm apart, centre to centre; one fingertip presses both under {APART_MM:.0f} mm")
    for hi_name, lo_name, axis_of, word in (("up", "down", up_of, "above"), ("right", "left", {"+z": 0, "-y": 0}, "to the right of")):
        if hi_name in at and lo_name in at and at[hi_name][1] == at[lo_name][1] and at[hi_name][1] in axis_of:
            ax = axis_of[at[hi_name][1]]
            if at[hi_name][0][ax] < at[lo_name][0][ax] - 2.0:
                bad.append(f"'{hi_name}' sits {'below' if word == 'above' else 'to the left of'} '{lo_name}' as the person sees "
                           f"it; it must be {word} it or level with it. Turn the breadboard in its seat or move one with forge_layout")
    return bad, "; ".join(notes) or f"{len(presses)} control(s) placed"


def sight_problem(body, c, n, u, v, hw, hh, eyes, bhi, blo):
    """Why a person cannot see all of the thing at `c` (facing n, half-sizes hw x hh along u, v), or None. From each
    place the eyes may be, a straight line to its centre and to each corner must meet no plastic: a window cut square
    on but deep, or narrower than the lit area, hides the edges from where the person actually sits."""
    import numpy as np
    pts = [("the centre", c + n * 0.3)] + ([(f"a corner", c + n * 0.3 + u * i * hw + v * j * hh) for i in (-1, 1) for j in (-1, 1)] if hw and hh else [])
    for e, where in eyes:
        facing = float(np.dot(n, e))
        if facing < 0.5:
            return (f"faces {np.degrees(np.arccos(max(-1.0, min(1.0, facing)))):.0f} degrees away from the person's eyes ({where}): "
                    "tilt its face towards them or turn the breadboard in its seat")
        hits = body.ray.intersects_any(np.array([p for _, p in pts]), np.array([e] * len(pts)))
        if hits.any():
            top = max(float(np.dot(n, np.array(b))) for b in (bhi, blo))
            deep = max(0.0, top - float(np.dot(n, c)))
            hidden = int(hits.sum())
            return (f"{hidden} of {len(pts)} points of it are hidden by the body from {where}. It sits about {deep:.0f} mm below "
                    "the surface: the wall round its window is in the line of sight. Widen or chamfer the window on the side "
                    "towards the eyes, thin the wall there, or bring the screen up to the surface")
    return None


REACH_MM = 2.0          # a fingertip presses a cap up to this far below the surface around it


def reach_problem(shell, caps, c, n, u, v, hw, hh):
    """Why a finger cannot press the cap at c (facing n), or None. It can when the cap's top is within REACH_MM of the
    outer surface around its opening, or when a printed cap rests on it and reaches that surface."""
    import numpy as np
    far = c + n * 300
    around = [far + u * (hw + 3) * i + v * (hh + 3) * j for i, j in ((1, 0), (-1, 0), (0, 1), (0, -1))]
    locs, rays, _ = shell.ray.intersects_location(np.array(around), np.array([-n] * 4), multiple_hits=False)
    if not len(locs):
        return None                                   # nothing around it: the cap stands free
    outer = max(float(np.dot(p, n)) for p in locs)
    top = float(np.dot(c, n))
    depth = outer - top
    if depth <= REACH_MM:
        return None
    for cap in caps:
        hit, _, _ = cap.ray.intersects_location(np.array([c - n * 2.0]), np.array([n]), multiple_hits=True)   # from below its top
        if len(hit):
            reach = max(float(np.dot(p, n)) for p in cap.vertices[np.abs((cap.vertices - c) @ u) < hw + 4])
            bottom = min(float(np.dot(p, n)) for p in hit)
            if bottom - top <= 1.5 and reach >= outer - 0.5:
                return None
            return (f"the printed cap over it starts {bottom - top:.1f} mm above the button and reaches {outer - reach:.1f} mm "
                    "short of the surface; it must rest on the button and reach the surface")
    return (f"its top is {depth:.1f} mm below the outer surface around its opening (a fingertip reaches about {REACH_MM:.0f} mm). "
            "Raise the build in its seat, or add a printed cap (a piece named 'cap') that rests on it and reaches the surface")
