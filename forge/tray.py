"""Modular bench tray system: the standard, the piece generator and the checks on generated pieces.

Tray standard v1. Printed pieces must stay compatible with each other, so these numbers are frozen
once the first test prints fit: a change means STANDARD = "v2", never an edit.

Frame of a piece: x = width, y = depth (hinge edge at +y, which is 'up' when hung on a wall),
z = up from the bench. Origin at the centre of the footprint, z = 0 at the underside.
"""
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STANDARD = "v1"
PITCH = 10.0                 # grid pitch
MODULE = 2 * PITCH           # every footprint side is a multiple of this; one dovetail per module
BASE_T = 4.0                 # base plate thickness (the dovetails live in this layer)
RIM_W, RIM_H = 3.0, 4.0      # retaining rim around a pocket
REAR_RIM_W = 8.0             # the +y rim is wider: it carries the hinge knuckles
DT_NECK, DT_TIP, DT_DEPTH = 4.0, 7.0, 4.0      # dovetail: width at the edge, width at the tip, protrusion (small enough that two sockets never sever a corner)
KNUCKLE_W, KNUCKLE_D, HINGE_BORE = 8.0, 8.0, 3.4   # knuckle length along x, outer diameter, pin bore (3 mm rod)
HINGE_Z = BASE_T + 14.0      # hinge axis height: clears a breadboard (8.5 mm) with jumper wires bent over
KEY_HEAD, KEY_SHANK, KEY_TRAVEL = 8.5, 4.5, 8.0  # wall keyhole: screw head, shank slot, slide distance
GRID_HOLE = 3.4              # M3 clearance holes on accessory plates


def load_json(rel):
    return json.loads((ROOT / rel).read_text())


def printers():
    return {p["printerId"]: p for p in load_json("catalogue/printers.json")}


def bench_parts():
    parts = {p["partId"]: p for p in load_json("catalogue/bench.json")}
    for p in parts.values():                    # a battery pack, holder or power feed plugs in by its own leads
        if p.get("category") == "power":
            p["on_leads"] = True
    for f in sorted((ROOT / "catalogue" / "boards").glob("*.json")):
        b = json.loads(f.read_text())
        parts[b["partId"]] = b
    from .parts import load_fetched
    for pid, p in load_fetched().items():        # parts found during a forge; never replace a tracked part
        parts.setdefault(pid, p)
    from .models import records
    for pid, rec in records().items():          # a fitted 3D model, where one has been fetched
        if pid in parts:
            parts[pid] = {**parts[pid], "model": rec}
    return parts


def _up(v):
    return math.ceil(v / MODULE - 1e-9) * MODULE


def spec_for(part, clearance):
    """What a tray piece for this catalogue part looks like, before any geometry is built."""
    w, d, h = part["mech"]["bbox"]
    pocket = [w + 2 * clearance, d + 2 * clearance]
    return {"pieceId": f"tray-{part['partId']}", "kind": "pocket", "for": part["partId"], "name": f"Tray for {part['name']}",
            "size": [_up(pocket[0] + 2 * RIM_W), _up(pocket[1] + RIM_W + REAR_RIM_W)], "pocket": pocket,
            "holds_h": h}


def plate_spec(modules_x, modules_y):
    return {"pieceId": f"plate-{modules_x}x{modules_y}", "kind": "plate", "for": None,
            "name": f"Accessory plate {int(modules_x * MODULE)} x {int(modules_y * MODULE)} mm (M3 holes on a 10 mm grid)",
            "size": [modules_x * MODULE, modules_y * MODULE]}


def dovetail_positions(length):
    return [-length / 2 + PITCH + MODULE * k for k in range(int(round(length / MODULE)))]


def keyhole_positions(size):
    w, l = size
    y = round((l / 4) / PITCH) * PITCH
    y = min(y, l / 2 - REAR_RIM_W - KEY_TRAVEL - KEY_HEAD / 2 - 2)
    xs = [0.0] if w < 3 * MODULE else [-(w / 2 - MODULE), w / 2 - MODULE]
    return [(x, y) for x in xs]


def knuckle_positions(width):
    """Tray knuckles sit on odd grid lines; the cover's knuckles take the even ones between them."""
    return [x for x in dovetail_positions(width)]


def build(spec, clearance=0.2):
    """Return the build123d solid for a piece spec."""
    from build123d import Align, Axis, Box, Cylinder, Polygon, Pos, Rot, extrude

    w, l = spec["size"]
    low = (Align.CENTER, Align.CENTER, Align.MIN)
    part = Pos(0, 0, 0) * Box(w, l, BASE_T, align=low)

    def tail(grow):          # trapezoid in plan, neck on the x axis, tip at +y, extruded through the base
        n, t, dp = DT_NECK / 2 + grow, DT_TIP / 2 + grow, DT_DEPTH + grow
        return extrude(Polygon((-n, -0.01), (n, -0.01), (t, dp), (-t, dp), align=None), BASE_T)

    for x in dovetail_positions(w):                                   # +y male, -y female
        part += Pos(x, l / 2, 0) * tail(0)
        part -= Pos(x, -l / 2, 0) * tail(clearance)
    for y in dovetail_positions(l):                                   # +x male, -x female
        part += Pos(w / 2, y, 0) * Rot(0, 0, -90) * tail(0)
        part -= Pos(-w / 2, y, 0) * Rot(0, 0, -90) * tail(clearance)

    if spec["kind"] == "pocket":
        pw, pl = spec["pocket"]
        rim_l = pl + RIM_W + REAR_RIM_W
        y0 = -rim_l / 2                                               # front of the rim block
        rim = Pos(0, 0, BASE_T) * Box(pw + 2 * RIM_W, rim_l, RIM_H, align=low)
        rim -= Pos(0, y0 + RIM_W + pl / 2, BASE_T) * Box(pw, pl, RIM_H, align=low)
        rim -= Pos(0, y0, BASE_T) * Box(MODULE, 3 * RIM_W, RIM_H, align=low)     # thumb notch at the front
        part += rim
        spec["pocket_centre"] = [0.0, y0 + RIM_W + pl / 2]
        rear_y = y0 + rim_l - REAR_RIM_W / 2                          # centre line of the rear rim
        spec["hinge_axis"] = {"y": rear_y, "z": HINGE_Z}
        for x in knuckle_positions(pw + 2 * RIM_W - MODULE) if pw + 2 * RIM_W >= 2 * MODULE else [0.0]:
            post = Pos(x, rear_y, BASE_T + RIM_H) * Box(KNUCKLE_W, KNUCKLE_D, HINGE_Z - BASE_T - RIM_H, align=low)
            barrel = Pos(x, rear_y, HINGE_Z) * Rot(0, 90, 0) * Cylinder(KNUCKLE_D / 2, KNUCKLE_W)
            bore = Pos(x, rear_y, HINGE_Z) * Rot(0, 90, 0) * Cylinder(HINGE_BORE / 2, KNUCKLE_W + 2)
            part += post
            part += barrel
            part -= bore
        spec.setdefault("knuckles_x", [x for x in (knuckle_positions(pw + 2 * RIM_W - MODULE)
                                                   if pw + 2 * RIM_W >= 2 * MODULE else [0.0])])
        for x, y in keyhole_positions(spec["size"]):                  # wall keyholes, slot runs toward +y
            part -= Pos(x, y, 0) * Cylinder(KEY_HEAD / 2, BASE_T / 2, align=low)
            part -= Pos(x, y + KEY_TRAVEL / 2, 0) * Box(KEY_SHANK, KEY_TRAVEL, BASE_T / 2, align=low)
            part -= Pos(x, y + KEY_TRAVEL, 0) * Cylinder(KEY_SHANK / 2, BASE_T / 2, align=low)
            part -= Pos(x, y + KEY_TRAVEL / 2, BASE_T / 2) * Box(KEY_HEAD, KEY_TRAVEL + KEY_HEAD, BASE_T / 2, align=low)
        spec["keyholes"] = keyhole_positions(spec["size"])
    else:
        nx, ny = int(w / PITCH) - 1, int(l / PITCH) - 1
        for i in range(nx):
            for j in range(ny):
                x, y = -w / 2 + PITCH * (i + 1), -l / 2 + PITCH * (j + 1)
                if abs(abs(x) - w / 2) < PITCH or abs(abs(y) - l / 2) < PITCH:
                    continue                                          # keep clear of the dovetails
                part -= Pos(x, y, 0) * Cylinder(GRID_HOLE / 2, BASE_T, align=low)
    return part


def check(spec, part, printer, catalogue):
    """Code checks on one generated piece. Returns a list of problems (empty = pass)."""
    problems = []
    w, l = spec["size"]
    if not part.is_valid or len(part.solids()) != 1:
        problems.append("not a single valid solid")
    if any(abs(s / MODULE - round(s / MODULE)) > 1e-6 for s in (w, l)):
        problems.append(f"footprint {w} x {l} mm is not a multiple of {MODULE} mm")
    bb = part.bounding_box()
    size = [bb.max.X - bb.min.X, bb.max.Y - bb.min.Y, bb.max.Z - bb.min.Z]
    bed = printer["bed_mm"]
    if not ((size[0] <= bed[0] and size[1] <= bed[1]) or (size[1] <= bed[0] and size[0] <= bed[1])) or size[2] > bed[2]:
        problems.append(f"{size[0]:.0f} x {size[1]:.0f} x {size[2]:.0f} mm does not fit the {printer['name']} bed")
    if spec["kind"] == "pocket":
        pw, pl, _ = catalogue[spec["for"]]["mech"]["bbox"]
        c = printer["fit_clearance_mm"]
        if spec["pocket"][0] < pw + 2 * c - 1e-6 or spec["pocket"][1] < pl + 2 * c - 1e-6:
            problems.append("pocket is smaller than the part plus fit clearance")
        from build123d import Align, Box, Pos
        cx, cy = spec["pocket_centre"]
        body = Pos(cx, cy, BASE_T) * Box(pw, pl, catalogue[spec["for"]]["mech"]["bbox"][2],
                                         align=(Align.CENTER, Align.CENTER, Align.MIN))
        if (part & body).volume > 0.5:
            problems.append("the part collides with the tray when seated in its pocket")
        if spec["holds_h"] + BASE_T + 1 > HINGE_Z - KNUCKLE_D / 2:
            problems.append("part is too tall for the hinge axis height")
        if not spec["keyholes"]:
            problems.append("no wall keyholes")
    spec["bbox"] = [round(v, 1) for v in size]
    spec["volume_cm3"] = round(part.volume / 1000, 1)
    return problems


def check_pair(a_spec, a, b_spec, b):
    """Two pieces slid together on each axis must interlock (the tail is inside the socket) without colliding."""
    from build123d import Pos
    problems = []
    for axis in ("x", "y"):
        i = 0 if axis == "x" else 1
        j = 1 - i
        shift = [0.0, 0.0, 0.0]
        shift[i] = a_spec["size"][i] / 2 + b_spec["size"][i] / 2
        shift[j] = (b_spec["size"][j] - a_spec["size"][j]) / 2        # corners on the same grid line
        moved = Pos(*shift) * b
        clash = (a & moved).volume
        if clash > 0.5:
            problems.append(f"{a_spec['pieceId']} + {b_spec['pieceId']} collide on {axis} ({clash:.1f} mm3)")
        bb = moved.bounding_box()
        abb = a.bounding_box()
        reach = (abb.max.X - bb.min.X) if axis == "x" else (abb.max.Y - bb.min.Y)
        if reach < DT_DEPTH - 0.5:
            problems.append(f"{a_spec['pieceId']} + {b_spec['pieceId']} do not interlock on {axis}")
    return problems


def default_specs(clearance):
    parts = bench_parts()
    specs = [spec_for(p, clearance) for p in parts.values() if p["category"] == "breadboard"]
    specs += [plate_spec(3, 3), plate_spec(4, 3)]
    return specs


def _plugs_into_breadboard(board):
    """The board's `seat` decides; an entry without one falls back to the old mount string."""
    if "seat" in board:
        return board["seat"] == "breadboard"
    return board.get("mount") == "breadboard"


def suggest(board_id, breadboard_id):
    """Onboarding: the pieces to print for what the user owns."""
    parts = bench_parts()
    board = parts.get(board_id)
    out, notes = [], []
    if breadboard_id in parts:
        out.append(f"tray-{breadboard_id}")
    if board and _plugs_into_breadboard(board):
        notes.append(f"The {board['name']} has its pins underneath, so it plugs into the breadboard; it needs no tray piece of its own.")
    elif board:
        out.append(f"tray-{board_id}")
    out.append("plate-3x3")
    return {"pieces": out, "notes": notes}
