"""Shell layout: pack a design's parts into two or three candidate packings, before any shell is drawn.

Pure code: no model, no network. Each part is a cylinder of diameter d and length l (its catalogue
dims) lying along an axis, packed as its axis-aligned box. A packing states its envelope, the openings
its parts need, the service access and the mount chosen for each part. A part without dims, mount or
access is refused by name: nothing is guessed.

Not wired into any gate or page yet.
"""
from pathlib import Path

OPENING_KINDS = ("touch", "light_out", "light_in", "cable", "airflow")
FACES = ("+x", "-x", "+y", "-y", "+z", "-z")
EPS = 1e-3

# Which outer face to try first for each kind of access. The first one nothing blocks is taken.
FACE_ORDER = {
    "light_out": ("+z", "-y", "+y", "+x", "-x", "-z"),
    "light_in": ("+z", "-y", "+y", "+x", "-x", "-z"),
    "touch": ("+z", "-y", "+y", "+x", "-x", "-z"),
    "cable": ("-y", "+y", "-x", "+x", "-z", "+z"),
    "airflow": ("+y", "-y", "+z", "-z", "+x", "-x"),
    "service": ("-z", "-y", "+y", "+z", "-x", "+x"),
}
# Mounts that hold a part in the wall itself, preferred for a part that needs an opening.
WALL_MOUNTS = ("panel_nut", "press_fit")


class LayoutRefused(ValueError):
    """A part cannot be packed as given, or the parts cannot be packed two different ways."""


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0


def _checked_one(n, part):
    """One part as {partId, d, l, zone, mount, access} (and ref, when it has one), or LayoutRefused naming it."""
    pid = part.get("partId") if isinstance(part, dict) else None
    ref = part.get("ref") if isinstance(part, dict) else None
    if not isinstance(pid, str) or not pid.strip():
        raise LayoutRefused(f"{ref or f'part {n}'} has no partId")
    name = f"{ref} ({pid})" if ref else pid
    dims = part.get("dims")
    if not isinstance(dims, dict) or not dims:
        raise LayoutRefused(f"{name}: no dims in its catalogue entry; a size is not guessed")
    for key in ("d", "l"):
        if not _number(dims.get(key)):
            raise LayoutRefused(f"{name}: dims has no usable {key} (d and l are needed, in mm, above zero); "
                                "a size is not guessed")
    for field in ("mount", "access"):
        value = part.get(field)
        if not isinstance(value, (list, tuple)) or not value or not all(isinstance(v, str) and v for v in value):
            raise LayoutRefused(f"{name}: no {field} in its catalogue entry; it is not guessed")
    out = {"partId": pid, "d": float(dims["d"]), "l": float(dims["l"]), "zone": dims.get("zone"),
           "mount": list(part["mount"]), "access": list(part["access"])}
    if ref:
        out = {"ref": ref, **out}
    return out


def _checked(parts):
    """The parts checked by _checked_one, in zone order, or LayoutRefused naming the first bad one."""
    out = [_checked_one(n, part) for n, part in enumerate(parts)]
    ids = [p.get("ref") or p["partId"] for p in out]
    for pid in ids:
        if ids.count(pid) > 1:
            raise LayoutRefused(f"{pid}: given {ids.count(pid)} times; each placed part needs its own "
                                f"{'ref' if any('ref' in p for p in out) else 'partId'}")
    # parts of one zone stay next to each other, zones in the order they first appear
    zones = []
    for p in out:
        if p["zone"] not in zones:
            zones.append(p["zone"])
    return sorted(out, key=lambda p: zones.index(p["zone"]))


def _size(part, axis):
    return [part["l"] if k == "xyz".index(axis) else part["d"] for k in range(3)]


def _in_line(parts, c):
    """Lying along x, end to end."""
    placed, x = [], c
    for p in parts:
        placed.append((p, [x, c, c], "x"))
        x += p["l"] + c
    return placed


def _side_by_side(parts, c):
    """Standing on end, in a row along x: every part's end faces +z."""
    placed, x = [], c
    for p in parts:
        placed.append((p, [x, c, c], "z"))
        x += p["d"] + c
    return placed


def _stacked(parts, c):
    """Lying along x in two layers, the second on top of the first."""
    if len(parts) < 2:
        return None
    half, run, split = sum(p["l"] for p in parts) / 2.0, 0.0, 0
    for n, p in enumerate(parts):
        run += p["l"]
        split = n + 1
        if run >= half:
            break
    split = min(split, len(parts) - 1)
    lower = _in_line(parts[:split], c)
    lift = max(p["d"] for p in parts[:split]) + c
    upper = [(p, [lo[0], lo[1], lo[2] + lift], axis) for p, lo, axis in _in_line(parts[split:], c)]
    return lower + upper


ARRANGEMENTS = (("in_line", _in_line), ("side_by_side", _side_by_side), ("stacked", _stacked))


def _overlap(lo_a, hi_a, lo_b, hi_b):
    return all(lo_a[k] < hi_b[k] - EPS and lo_b[k] < hi_a[k] - EPS for k in range(3))


def _way_out_is_clear(me, face, env, others):
    """Nothing else sits between the part and the outer face."""
    i = "xyz".index(face[1])
    lo, hi = list(me["min"]), list(me["max"])
    if face[0] == "+":
        lo[i], hi[i] = me["max"][i], env[i]
    else:
        lo[i], hi[i] = 0.0, me["min"][i]
    return not any(_overlap(lo, hi, o["min"], o["max"]) for o in others)


def _clear_face(me, kind, env, placed):
    others = [o for o in placed if o is not me]
    for face in FACE_ORDER[kind]:
        if _way_out_is_clear(me, face, env, others):
            return face
    return None


def _mount(part, needs_opening):
    if needs_opening:
        for m in part["mount"]:
            if m in WALL_MOUNTS:
                return m
    return part["mount"][0]


def _packing(name, placement, c):
    """The packing dict for one arrangement, or None when a part cannot be reached in it."""
    placed = []
    for p, lo, axis in placement:
        size = _size(p, axis)
        kind = next((a for a in p["access"] if a in OPENING_KINDS), None)
        tag = {"ref": p["ref"]} if "ref" in p else {}
        placed.append({**tag, "partId": p["partId"], "min": [round(v, 4) for v in lo],
                       "max": [round(lo[k] + size[k], 4) for k in range(3)], "axis": axis,
                       "mount": _mount(p, kind is not None), "_kind": kind, "_service": "service" in p["access"]})
    env = [round(max(q["max"][k] for q in placed) + c, 4) for k in range(3)]
    openings, service = [], []
    for q in placed:
        tag = {"ref": q["ref"]} if "ref" in q else {}
        if q["_kind"]:
            face = _clear_face(q, q["_kind"], env, placed)
            if face is None:
                return None
            i = "xyz".index(face[1])
            u, v = [k for k in range(3) if k != i]
            centre = [round((q["min"][k] + q["max"][k]) / 2.0, 4) for k in range(3)]
            centre[i] = env[i] if face[0] == "+" else 0.0
            openings.append({**tag, "partId": q["partId"], "access": q["_kind"], "face": face,
                             "width_mm": round(q["max"][u] - q["min"][u], 4),
                             "height_mm": round(q["max"][v] - q["min"][v], 4), "centre": centre})
        if q["_service"]:
            face = _clear_face(q, "service", env, placed)
            if face is None:
                return None
            service.append({**tag, "partId": q["partId"], "face": face})
    return {"name": name, "clearance_mm": c,
            "envelope": {"width_mm": env[0], "depth_mm": env[1], "height_mm": env[2]},
            "parts": [{k: v for k, v in q.items() if not k.startswith("_")} for q in placed],
            "openings": openings, "service": service}


def _same_box(a, b):
    ea, eb = sorted(a["envelope"].values()), sorted(b["envelope"].values())
    return all(abs(x - y) <= 0.5 for x, y in zip(ea, eb))


def pack(parts, clearance_mm=2.0):
    """Two or three packings of the parts that differ in arrangement. The parts are not changed."""
    if not _number(clearance_mm):
        raise LayoutRefused(f"clearance_mm must be above zero, not {clearance_mm!r}")
    c = float(clearance_mm)
    checked = _checked(parts)
    if not checked:
        raise LayoutRefused("no parts to pack")
    packings = []
    for name, arrange in ARRANGEMENTS:
        placement = arrange(checked, c)
        packing = _packing(name, placement, c) if placement else None
        if packing and not any(_same_box(packing, other) for other in packings):
            packings.append(packing)
    if len(packings) < 2:
        raise LayoutRefused("these parts do not pack two different ways: every arrangement has the same outer box")
    return packings[:3]


BOARD_REF = "U1"            # as forge.bench.BOARD_REF
BREADBOARD_REF = "BB1"


def _design_entries(parts, board, breadboard, catalogue, leave_out=(), refused=None):
    """The design's parts as pack() entries, each with its ref: the board as U1, the breadboard as BB1, then
    the design's parts in order. Refs in leave_out and parts the catalogue marks `wiring: true` are skipped.
    A part that cannot be packed raises LayoutRefused naming its ref, or, when `refused` is a list, is
    appended to it as {ref, partId, reason} and left out."""
    skip = set(leave_out or ())
    given = [(BOARD_REF, (board or {}).get("partId"), board), (BREADBOARD_REF, (breadboard or {}).get("partId"), breadboard)]
    for n, part in enumerate(parts):
        ref, pid = part.get("ref"), part.get("partId")
        if not isinstance(ref, str) or not ref.strip():
            ref = f"part {n}"
        given.append((ref, pid, catalogue.get(pid) if isinstance(pid, str) else None))
    out = []
    for n, (ref, pid, entry) in enumerate(given):
        if ref in skip or (entry or {}).get("wiring") is True:
            continue
        try:
            if entry is None:
                raise LayoutRefused(f"{ref} ({pid}): not in the catalogue")
            item = {"ref": ref, "partId": pid, **{k: entry.get(k) for k in ("dims", "mount", "access")}}
            if isinstance(item["mount"], str):
                item["mount"] = [item["mount"]]      # a board states its one mount as a string
            if isinstance(item["access"], str):
                item["access"] = [item["access"]]
            _checked_one(n, item)
            out.append(item)
        except LayoutRefused as e:
            if refused is None:
                raise
            refused.append({"ref": ref, "partId": pid, "reason": str(e)})
    return out


def design_refusals(parts, board, breadboard, catalogue, leave_out=()):
    """[{ref, partId, reason}] for every part of the design that pack_design would refuse."""
    refused = []
    _design_entries(parts, board, breadboard, catalogue, leave_out, refused)
    return refused


def pack_design(parts, board, breadboard, catalogue, leave_out=(), clearance_mm=2.0):
    """pack() for a forge design: parts is phase-5/design.json's list of {ref, partId}, catalogue {partId: entry}.

    The board is packed as U1 and the breadboard as BB1 unless left out. Every placed part, opening and
    service entry carries its ref, so two of one part are both placed. Wiring is skipped by the catalogue's
    `wiring` mark only. A part without dims, mount or access raises LayoutRefused naming its ref."""
    entries = _design_entries(parts, board, breadboard, catalogue, leave_out)
    return pack(entries, clearance_mm)


class _Solid:
    """The little of a mesh forge.render._show needs: vertices, faces, face_normals."""

    def __init__(self, vertices, faces, np):
        v, f = np.array(vertices, dtype=float), np.array(faces, dtype=int)
        tri = v[f]
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        inward = np.einsum("ij,ij->i", n, tri.mean(1) - v.mean(0)) < 0
        f[inward] = f[inward][:, ::-1]
        n[inward] *= -1
        self.vertices, self.faces = v, f
        self.face_normals = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def _cylinder(part, np, segments=24):
    a = "xyz".index(part["axis"])
    u, v = [k for k in range(3) if k != a]
    lo, hi = part["min"], part["max"]
    r = (hi[u] - lo[u]) / 2.0
    vertices = []
    for end in (lo[a], hi[a]):
        for s in range(segments):
            t = 2 * np.pi * s / segments
            p = [0.0, 0.0, 0.0]
            p[a], p[u], p[v] = end, lo[u] + r + r * np.cos(t), lo[v] + r + r * np.sin(t)
            vertices.append(p)
    for end in (lo[a], hi[a]):
        p = [0.0, 0.0, 0.0]
        p[a], p[u], p[v] = end, lo[u] + r, lo[v] + r
        vertices.append(p)
    faces, n = [], segments
    for i in range(n):
        j = (i + 1) % n
        faces += [(i, j, n + j), (i, n + j, n + i), (2 * n, j, i), (2 * n + 1, n + i, n + j)]
    return _Solid(vertices, faces, np)


def _box_edges(env):
    w, d, h = env
    corners = [(x, y, z) for x in (0, w) for y in (0, d) for z in (0, h)]
    return [(p, q) for n, p in enumerate(corners) for q in corners[n + 1:]
            if sum(1 for k in range(3) if p[k] != q[k]) == 1]


def _opening_patch(opening):
    i = "xyz".index(opening["face"][1])
    u, v = [k for k in range(3) if k != i]
    c, hw, hh = opening["centre"], opening["width_mm"] / 2.0, opening["height_mm"] / 2.0
    quad = []
    for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        p = list(c)
        p[u], p[v] = c[u] + su * hw, c[v] + sv * hh
        quad.append(p)
    return quad


def render(packing, path):
    """A massing picture of the packing: the envelope as a wire box, parts as cylinders, openings as patches."""
    import numpy as np
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    from forge.render import _show

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    e = packing["envelope"]
    env = [float(e["width_mm"]), float(e["depth_mm"]), float(e["height_mm"])]
    palette = [(0.2, 0.6, 0.55), (0.85, 0.55, 0.2), (0.45, 0.5, 0.8), (0.75, 0.4, 0.5), (0.55, 0.7, 0.3),
               (0.6, 0.6, 0.6)]
    meshes = [(_cylinder(p, np), palette[n % len(palette)]) for n, p in enumerate(packing["parts"])]
    fig = plt.figure(figsize=(5.4, 4.2))
    ax = fig.add_subplot(projection="3d")
    _show(ax, meshes, 26, -55, np, Poly3DCollection)
    for p, q in _box_edges(env):
        ax.plot([p[0], q[0]], [p[1], q[1]], [p[2], q[2]], color=(0.3, 0.3, 0.3), linewidth=0.8)
    if packing["openings"]:
        ax.add_collection3d(Poly3DCollection([_opening_patch(o) for o in packing["openings"]],
                                             facecolors=(0.95, 0.85, 0.2, 0.45), edgecolors=(0.6, 0.5, 0.0)))
    r = max(env) / 2.0
    ax.set_xlim(env[0] / 2 - r, env[0] / 2 + r)
    ax.set_ylim(env[1] / 2 - r, env[1] / 2 + r)
    ax.set_zlim(env[2] / 2 - r, env[2] / 2 + r)
    ax.set_title(f"{packing['name']}: {env[0]:g} x {env[1]:g} x {env[2]:g} mm", fontsize=9)
    fig.savefig(path, dpi=70, format="png")
    plt.close(fig)
    return path
