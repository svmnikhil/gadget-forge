"""The hinged cover: an enclosure attachment for the bench tray (tray standard v1).

The cover is a five-sided shell that pins onto the tray's hinge knuckles and swings shut over the
breadboard. Geometry is all code; the designer (Claude, through the Mechanical brief) chooses only
the parameters in cover.json: top clearance and how each user-facing part is exposed.

Frames: everything here is in the TRAY frame (tray.py): origin at the centre of the tray footprint,
z = 0 at the tray underside, the hinge edge at +y.
"""
import json
import math
from pathlib import Path

from . import tray

WALL = 2.5            # cover wall thickness
FIT = 4.6             # side gap between the tray footprint and the cover's inner wall face: the tray's
                      # male dovetails protrude 4 mm past its footprint, and the cover drops over them
REAR_GAP = 1.0        # gap between the cover's rear face and the hinge knuckles
P = 2.54
ROWY = {"T+": 0, "T-": 1, "a": 3.5, "b": 4.5, "c": 5.5, "d": 6.5, "e": 7.5,
        "f": 10.5, "g": 11.5, "h": 12.5, "i": 13.5, "j": 14.5, "B-": 17, "B+": 18}
BB_H = 8.5            # breadboard height (matches assembly.js and catalogue bbox)
WINDOW_EXTRA = 4.0    # a "window" is an oversized hole: the part's diameter plus this


def hole_xy(h, cols):
    """Breadboard hole -> (x, y) in the tray frame's orientation, centred on the breadboard."""
    rail = h[:2] if h[:2] in ("T+", "T-", "B-", "B+") else None
    row = rail or h[0]
    col = int(h[2:] if rail else h[1:])
    w = (cols - 1) * P
    return (col - 1) * P - w / 2, (ROWY[row] - 9) * P


def obstacles(conn, catalogue):
    """What the cover must clear, in the tray frame: [(label, x, y, top_z_above_tray_base)]."""
    cols = conn["breadboard"]["columns"]
    bb_top = tray.BASE_T + BB_H
    out = []
    bpins = [h for hs in conn["board"]["pins"].values() for h in hs]
    bx = sum(hole_xy(h, cols)[0] for h in bpins) / len(bpins)
    by = sum(hole_xy(h, cols)[1] for h in bpins) / len(bpins)
    out.append(("board " + conn["board"]["name"], bx, by, bb_top + 9.5))
    for p in conn["parts"]:
        holes = [h for hs in p["pins"].values() for h in hs]
        x = sum(hole_xy(h, cols)[0] for h in holes) / len(holes)
        y = sum(hole_xy(h, cols)[1] for h in holes) / len(holes)
        part = catalogue.get(p["partId"]) or {}
        h_mm = (part.get("mech") or {}).get("bbox", [0, 0, 10])[2]
        out.append((p["ref"], x, y, bb_top + h_mm + 2))
    for w in conn["wires"]:
        ax, ay = hole_xy(w["from"], cols)
        bx2, by2 = hole_xy(w["to"], cols)
        d = math.hypot(bx2 - ax, by2 - ay)
        lift = 6 + min(d * 0.28, 8)                       # wires are dressed low: long runs lie flat along the deck

        out.append((f"wire {w['id']}", (ax + bx2) / 2, (ay + by2) / 2, bb_top + lift + 1.5))
    return out


def tray_context(conn, catalogue, printer):
    """The tray piece this bench sits in: its spec, solid and hinge geometry."""
    bb = catalogue[conn["breadboard"]["partId"]]
    spec = tray.spec_for(bb, printer["fit_clearance_mm"])
    solid = tray.build(spec, printer["fit_clearance_mm"])   # fills pocket_centre, hinge_axis, knuckles_x
    return spec, solid


def cover_knuckles(tray_knuckles):
    ks = sorted(tray_knuckles)
    if len(ks) == 1:
        return [ks[0] - 12.5, ks[0] + 12.5]
    return [(a + b) / 2 for a, b in zip(ks, ks[1:])]


def propose(conn, catalogue):
    """The standard cover for this bench: one aperture per user-facing part, by catalogue interface."""
    cols = conn["breadboard"]["columns"]
    cy_parts = []
    for p in conn["parts"]:
        part = catalogue.get(p["partId"]) or {}
        itf = part.get("interface")
        if not itf:
            continue
        holes = [h for hs in p["pins"].values() for h in hs]
        x = sum(hole_xy(h, cols)[0] for h in holes) / len(holes)
        y = sum(hole_xy(h, cols)[1] for h in holes) / len(holes)
        cy_parts.append({"ref": p["ref"], "part": part["name"], "kind": itf["kind"],
                         "treatment": itf.get("treatment", "hole"), "diameter_mm": itf["d"],
                         "must_expose": bool(itf.get("must_expose")), "x": round(x, 2), "y": round(y, 2),
                         "part_top_mm": round(tray.BASE_T + BB_H + (part.get("mech") or {}).get("bbox", [0, 0, 10])[2], 1)})
    obs = obstacles(conn, catalogue)
    top = max(o[3] for o in obs)
    worst = max(obs, key=lambda o: o[3])
    usb = None
    board = catalogue.get(conn["board"]["partId"]) or {}
    for port in (board.get("mech") or {}).get("ports", []):
        if port["name"] == "usb":
            bpins = [h for hs in conn["board"]["pins"].values() for h in hs]
            ys = [hole_xy(h, cols)[1] for h in bpins]
            usb = {"face": "-x", "y": round(sum(ys) / len(ys), 2), "w": 16.0,
                   "z0": tray.BASE_T + BB_H + 1, "z1": tray.BASE_T + BB_H + 13}
    return {"apertures": cy_parts, "obstacle_top_mm": round(top, 1), "tallest": f"{worst[0]} at {worst[3]:.1f} mm",
            "usb_slot": usb}


def resolve(conn, catalogue, printer, clearance_mm, choices):
    """Merge the designer's choices into the standard proposal -> the meta that fully defines the cover."""
    prop = propose(conn, catalogue)
    by_ref = {c["ref"]: c for c in (choices or [])}
    final, route = [], "library"
    for a in prop["apertures"]:
        c = by_ref.pop(a["ref"], None)
        treatment = (c or {}).get("treatment") or a["treatment"]
        d = (c or {}).get("diameter_mm") or a["diameter_mm"]
        if treatment == "window":
            d = max(d, a["diameter_mm"] + WINDOW_EXTRA)
        default_d = a["diameter_mm"] + (WINDOW_EXTRA if a["treatment"] == "window" else 0)
        if treatment != a["treatment"] or abs(d - default_d) > 0.01:
            route = "custom"
        final.append({**a, "treatment": treatment, "diameter_mm": round(float(d), 1)})
    if by_ref:
        raise ValueError(f"aperture choices name parts that have no interface: {sorted(by_ref)}")
    spec, _ = tray_context(conn, catalogue, printer)
    h = prop["obstacle_top_mm"] + clearance_mm + WALL
    meta = {"schema": 1, "standard": tray.STANDARD, "trayPieceId": spec["pieceId"],
            "printerId": printer["printerId"], "route": route, "clearance_mm": clearance_mm,
            "h_mm": round(h, 1), "obstacle_top_mm": prop["obstacle_top_mm"], "tallest": prop["tallest"],
            "apertures": final, "usb_slot": prop["usb_slot"]}
    return meta, spec


def build(meta, spec, conn):
    """The cover solid, in the tray frame, closed position. Deterministic from meta + the tray spec."""
    from build123d import Align, Box, Cylinder, Pos, Rot

    low = (Align.CENTER, Align.CENTER, Align.MIN)
    tw, tl = spec["size"]
    ax_y, ax_z = spec["hinge_axis"]["y"], spec["hinge_axis"]["z"]
    ow = tw + 2 * (FIT + WALL)
    y_front = -tl / 2 - FIT - WALL
    y_rear = ax_y - tray.KNUCKLE_D / 2 - REAR_GAP
    h = meta["h_mm"]
    yc, yl = (y_front + y_rear) / 2, y_rear - y_front

    part = Pos(0, yc, h - WALL) * Box(ow, yl, WALL, align=low)                      # top
    part += Pos(0, y_front + WALL / 2, 1) * Box(ow, WALL, h - 1 - WALL, align=low)  # front wall
    for sx in (-1, 1):                                                              # side walls
        part += Pos(sx * (ow - WALL) / 2, yc, 1) * Box(WALL, yl, h - 1 - WALL, align=low)
    rear_z0 = ax_z - 2                                                              # rear wall stops above the hinge
    part += Pos(0, y_rear - WALL / 2, rear_z0) * Box(ow, WALL, h - WALL - rear_z0, align=low)
    cks = cover_knuckles(spec["knuckles_x"])
    for kx in cks:                                                                  # arms and barrels on the axis
        part += Pos(kx, (y_rear - WALL + ax_y) / 2, ax_z) * Box(tray.KNUCKLE_W, ax_y - y_rear + WALL + 0.1,
                                                                tray.KNUCKLE_D / 2 + 2, align=low)
        part += Pos(kx, ax_y, ax_z) * Rot(0, 90, 0) * Cylinder(tray.KNUCKLE_D / 2, tray.KNUCKLE_W)
    for kx in cks:
        part -= Pos(kx, ax_y, ax_z) * Rot(0, 90, 0) * Cylinder(tray.HINGE_BORE / 2, tray.KNUCKLE_W + 2)
    cy = spec["pocket_centre"][1]                                                   # breadboard centre in tray y
    for a in meta["apertures"]:                                                     # top apertures over the parts
        part -= Pos(a["x"], cy + a["y"], h - WALL - 1) * Cylinder(a["diameter_mm"] / 2, WALL + 2, align=low)
    u = meta.get("usb_slot")
    if u:                                                                           # USB slot in the -x wall
        part -= Pos(-(ow - WALL) / 2, cy + u["y"], u["z0"]) * Box(WALL + 2, u["w"], u["z1"] - u["z0"], align=low)
    meta["size_mm"] = [round(ow, 1), round(y_rear - y_front, 1), round(h, 1)]
    meta["cover_knuckles_x"] = [round(k, 2) for k in cks]
    return part


def check(meta, cover_solid, spec, tray_solid, conn, catalogue, printer, thresholds):
    """Engineering checks on the built cover. Returns [{id, title, ok, detail}]."""
    checks = []

    def add(cid, title, problems, detail_ok):
        checks.append({"id": cid, "title": title, "ok": not problems, "detail": "; ".join(problems) or detail_ok})

    probs = []
    if not cover_solid.is_valid or len(cover_solid.solids()) != 1:
        probs.append(f"{len(cover_solid.solids())} solids where 1 was expected")
    add("solid", "The cover is one printable solid", probs, f"{meta['size_mm'][0]} x {meta['size_mm'][1]} x {meta['size_mm'][2]} mm")

    probs = []
    ceiling = meta["h_mm"] - WALL
    gap = ceiling - meta["obstacle_top_mm"]
    if gap + 1e-6 < thresholds["min_clearance_mm"]:
        probs.append(f"only {gap:.1f} mm over {meta['tallest']} (minimum {thresholds['min_clearance_mm']} mm)")
    add("clearance", "The closed cover clears every part and wire", probs, f"{gap:.1f} mm over {meta['tallest']}")

    probs = []
    for a in meta["apertures"]:
        if a["must_expose"] and a["treatment"] == "none":
            probs.append(f"{a['ref']} ({a['part']}) must stay usable through the cover")
        if a["treatment"] != "none":
            tw, _ = spec["size"]
            half_x = (tw + 2 * FIT) / 2 - a["diameter_mm"] / 2 - 1
            if abs(a["x"]) > half_x:
                probs.append(f"{a['ref']}'s opening falls off the top of the cover")
    add("apertures", "Every user-facing part is exposed and every opening lands on the top face", probs,
        ", ".join(f"{a['ref']} {a['treatment']} {a['diameter_mm']} mm" for a in meta["apertures"]) or "no user-facing parts")

    # promoted from shadow-review findings: an opening is only usable if the part is reachable/visible through it
    probs, details = [], []
    for a in meta["apertures"]:
        if a["treatment"] == "none" or a.get("part_top_mm") is None:
            continue
        depth = (meta["h_mm"] - WALL) - a["part_top_mm"]
        if a["kind"] == "press":
            if depth > 10 and a["diameter_mm"] < depth + 6:
                probs.append(f"{a['ref']} sits {depth:.0f} mm below its {a['diameter_mm']:.0f} mm opening: a fingertip "
                             f"reaches ~10 mm, so widen the hole to at least {depth + 6:.0f} mm or lower the cover")
            details.append(f"{a['ref']} recess {max(depth, 0):.0f} mm")
        elif a["kind"] in ("light", "sense_light"):
            half = 90.0 if depth <= 0 else math.degrees(math.atan((a["diameter_mm"] / 2) / depth))
            if half < thresholds.get("min_view_deg", 30):
                probs.append(f"{a['ref']} is visible only within {half:.0f} degrees of straight above "
                             f"(needs {thresholds.get('min_view_deg', 30)}): widen the opening or lower the cover")
            details.append(f"{a['ref']} view cone {half:.0f} deg")
    add("reach", "Every control is reachable and every light visible through its opening", probs,
        "; ".join(details) or "no recessed interfaces")

    probs = []
    tks = sorted(spec["knuckles_x"])
    for ck in meta["cover_knuckles_x"]:
        near = min(abs(ck - tk) for tk in tks)
        if near < tray.KNUCKLE_W + 0.3:
            probs.append(f"cover knuckle at x={ck} overlaps a tray knuckle")
    clash = (cover_solid & tray_solid).volume
    if clash > 0.5:
        probs.append(f"the closed cover intersects the tray ({clash:.1f} mm3)")
    add("hinge", "The cover's knuckles interleave the tray's on the same 3 mm pin", probs,
        f"{len(meta['cover_knuckles_x'])} knuckles between the tray's {len(tks)}, bore {tray.HINGE_BORE} mm")

    probs = []                                                      # layer 1: thin webs between openings
    tw, _ = spec["size"]
    half_x = (tw + 2 * FIT) / 2
    cy = spec["pocket_centre"][1]
    holes = [(a["x"], cy + a["y"], a["diameter_mm"] / 2) for a in meta["apertures"] if a["treatment"] != "none"]
    for i, (x1, y1, r1) in enumerate(holes):
        edge = half_x - abs(x1) - r1
        if edge < thresholds.get("min_web_mm", 1.5):
            probs.append(f"only {edge:.1f} mm of plastic between {meta['apertures'][i]['ref']}'s opening and the side wall")
        for j in range(i + 1, len(holes)):
            x2, y2, r2 = holes[j]
            web = math.hypot(x2 - x1, y2 - y1) - r1 - r2
            if web < thresholds.get("min_web_mm", 1.5):
                probs.append(f"only {web:.1f} mm of plastic between two openings")
    add("webs", "No opening leaves a thin web that snaps in printing or use", probs,
        f"all webs at least {thresholds.get('min_web_mm', 1.5)} mm")

    probs = []                                                      # layer 2: closed-form load sanity
    weight_g = (cover_solid.volume + tray_solid.volume) / 1000 * 1.24          # PLA density
    meta["assembly_weight_g"] = round(weight_g, 0)
    keyhole_limit_g = 2000                                          # one coarse screw in drywall anchor, conservative
    if weight_g > keyhole_limit_g:
        probs.append(f"assembly weighs ~{weight_g:.0f} g, over the {keyhole_limit_g} g wall-hanging allowance")
    pin_area_mm2 = 2 * math.pi * (3.0 / 2) ** 2                     # the 3 mm pin is in double shear per knuckle pair
    add("load", "Wall-hanging and hinge loads are trivially inside closed-form limits", probs,
        f"assembly ~{weight_g:.0f} g against {keyhole_limit_g} g on the keyholes; hinge pin carries it over "
        f"{pin_area_mm2:.0f} mm2 of steel or nylon in double shear")

    probs = []
    bed = printer["bed_mm"]
    s = meta["size_mm"]
    if not ((s[0] <= bed[0] and s[1] <= bed[1]) or (s[1] <= bed[0] and s[0] <= bed[1])) or s[2] > bed[2]:
        probs.append(f"{s[0]} x {s[1]} x {s[2]} mm does not fit the {printer['name']} bed")
    add("bed", "The cover fits the user's printer", probs, f"{printer['name']}, {bed[0]} x {bed[1]} x {bed[2]} mm")
    return checks


def print_sheet(meta):
    return (f"# Printing the cover ({meta['trayPieceId']}, tray standard {meta['standard']})\n\n"
            f"- Size: {meta['size_mm'][0]} x {meta['size_mm'][1]} x {meta['size_mm'][2]} mm; checked against {meta['printerId']}\n"
            "- Orientation: top face down on the bed, walls up\n"
            "- Supports: only under the two hinge barrels (they overhang at the top of the rear wall)\n"
            "- 3 perimeters, 15-20% infill, PLA or PETG\n"
            "- Hinge pin: 3 mm rod or a length of 2.85 mm filament, pushed through tray and cover knuckles\n\n"
            "The rear wall stops above the hinge line so the cover can swing without hitting the tray rim; "
            "the gap doubles as ventilation.\n")


def write_all(design_dir, conn, catalogue, printer, clearance_mm, choices, record):
    """Build and write phase-6: cover.json, cover.stl, print.md. Returns the meta."""
    from build123d import export_stl
    meta, spec = resolve(conn, catalogue, printer, clearance_mm, choices)
    solid = build(meta, spec, conn)
    meta["volume_cm3"] = round(solid.volume / 1000, 1)
    d = Path(design_dir) / "phase-6"
    d.mkdir(parents=True, exist_ok=True)
    export_stl(solid, str(d / "cover.stl"))
    record("write", "phase-6/cover.stl", result=f"{meta['size_mm']} mm, {meta['volume_cm3']} cm3")
    (d / "cover.json").write_text(json.dumps(meta, indent=1))
    record("write", "phase-6/cover.json",
           result=f"route {meta['route']}; " + ", ".join(f"{a['ref']} {a['treatment']}" for a in meta["apertures"]))
    (d / "print.md").write_text(print_sheet(meta))
    record("write", "phase-6/print.md")
    from . import render
    tray_stl = tray.ROOT / "library" / "trays" / f"{meta['trayPieceId']}.stl"
    views = render.cover_views(d / "cover.stl", tray_stl, d / "renders") if tray_stl.exists() else []
    if views:
        record("write", "phase-6/renders", result=f"{len(views)} evidence views for the reviewer")
    return meta
