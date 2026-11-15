"""Enclosure model: a revolved (lathe) body generated from a few parameters, written as binary STL.
The agent proposes the numbers; this code builds the solid and checks it."""
import json
import math
import struct
from pathlib import Path

SEG = 72


def profile(p):
    """Closed wall cross-section in (r, z), mm. Tail closed, front open."""
    Rb, Rh, w = p["body_outer_d_mm"] / 2, p["head_outer_d_mm"] / 2, p["wall_mm"]
    Lb, Lh = p["body_len_mm"], p["head_len_mm"]
    t = max(2.0, abs(Rh - Rb))                       # taper between body and head
    top = Lb + t + Lh
    return [(0, 0), (Rb, 0), (Rb, Lb), (Rh, Lb + t), (Rh, top),
            (Rh - w, top), (Rh - w, Lb + t), (Rb - w, Lb), (Rb - w, w), (0, w)]


def triangles(p):
    prof, tris = profile(p), []
    for i in range(SEG):
        a0, a1 = 2 * math.pi * i / SEG, 2 * math.pi * (i + 1) / SEG
        for (r0, z0), (r1, z1) in zip(prof, prof[1:] + prof[:1]):
            P0, P1 = (r0 * math.cos(a0), r0 * math.sin(a0), z0), (r0 * math.cos(a1), r0 * math.sin(a1), z0)
            Q0, Q1 = (r1 * math.cos(a0), r1 * math.sin(a0), z1), (r1 * math.cos(a1), r1 * math.sin(a1), z1)
            if r0 > 0 and r1 > 0:
                tris += [(P0, Q0, Q1), (P0, Q1, P1)]
            elif r1 > 0:
                tris.append((P0, Q0, Q1))
            elif r0 > 0:
                tris.append((P0, Q0, P1))
    return tris


def write_stl(p, path):
    tris = triangles(p)
    with open(path, "wb") as f:
        f.write(b"GadgetForge enclosure".ljust(80, b" "))
        f.write(struct.pack("<I", len(tris)))
        for a, b, c in tris:
            f.write(struct.pack("<12fH", 0, 0, 0, *a, *b, *c, 0))
    return len(tris)


def read_stl(path):
    data = Path(path).read_bytes()
    n = struct.unpack("<I", data[80:84])[0]
    out = []
    for i in range(n):
        v = struct.unpack("<12f", data[84 + i * 50: 84 + i * 50 + 48])
        out.append((v[3:6], v[6:9], v[9:12]))
    return out


def watertight(tris):
    """Every edge of the solid must be shared by exactly two triangles."""
    key = lambda v: tuple(round(x, 3) for x in v)
    edges = {}
    for t in tris:
        a, b, c = map(key, t)
        if len({a, b, c}) < 3:
            continue
        for e in ((a, b), (b, c), (c, a)):
            k = tuple(sorted(e))
            edges[k] = edges.get(k, 0) + 1
    return bool(edges) and all(n == 2 for n in edges.values())


def requirements(bom, catalogue):
    """What the enclosure must hold, from the verified BOM and the parts catalogue."""
    need = {"body_d": 0.0, "body_l": 0.0, "head_d": 0.0, "head_l": 0.0, "parts": []}
    for line in bom:
        dims = (catalogue.get(line.get("partId")) or {}).get("dims")
        if not dims:
            continue
        z = dims.get("zone", "body")
        need[f"{z}_d"] = max(need[f"{z}_d"], dims["d"])
        need[f"{z}_l"] += dims["l"] * line.get("qty", 1)
        need["parts"].append({"partId": line["partId"], **dims})
    return need


def check(p, need, t):
    problems = []
    w = p["wall_mm"]
    if not (t["min_wall_mm"] <= w <= t["max_wall_mm"]):
        problems.append(f"wall {w} mm outside {t['min_wall_mm']}-{t['max_wall_mm']} mm (printable)")
    for zone, d_key, l_key in (("body", "body_outer_d_mm", "body_len_mm"), ("head", "head_outer_d_mm", "head_len_mm")):
        inner = p[d_key] - 2 * w
        if need[f"{zone}_d"] and inner < need[f"{zone}_d"] + t["clearance_mm"]:
            problems.append(f"{zone} inner diameter {inner:.1f} mm < {need[f'{zone}_d'] + t['clearance_mm']:.1f} mm needed")
        margin = t["body_margin_mm"] if zone == "body" else t["head_margin_mm"]
        if need[f"{zone}_l"] and p[l_key] - (w if zone == "body" else 0) < need[f"{zone}_l"] + margin:
            problems.append(f"{zone} length {p[l_key]:.1f} mm < {need[f'{zone}_l'] + margin + (w if zone == 'body' else 0):.1f} mm needed")
    total = p["body_len_mm"] + p["head_len_mm"] + max(2.0, abs(p["head_outer_d_mm"] - p["body_outer_d_mm"]) / 2)
    if total > t["max_total_len_mm"]:
        problems.append(f"total length {total:.0f} mm > {t['max_total_len_mm']} mm print bed")
    if p["head_outer_d_mm"] < p["body_outer_d_mm"]:
        problems.append("head narrower than body")
    return problems, round(total, 1)


# ---- General enclosures: a hollow main body (tube or open box) plus solid features -------------
def _quad(a, b, c, d):
    return [(a, b, c), (a, c, d)]


def _box(w, d, h):
    """Solid box, base centred on the origin, z from 0 to h."""
    x, y = w / 2, d / 2
    v = [(-x, -y, 0), (x, -y, 0), (x, y, 0), (-x, y, 0), (-x, -y, h), (x, -y, h), (x, y, h), (-x, y, h)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return [t for q in f for t in _quad(*[v[i] for i in q])]


def _open_box(w, d, h, wall):
    """Hollow box open at the top: the cavity the parts sit in."""
    x, y, xi, yi = w / 2, d / 2, w / 2 - wall, d / 2 - wall
    o = [(-x, -y, 0), (x, -y, 0), (x, y, 0), (-x, y, 0), (-x, -y, h), (x, -y, h), (x, y, h), (-x, y, h)]
    i = [(-xi, -yi, wall), (xi, -yi, wall), (xi, yi, wall), (-xi, yi, wall), (-xi, -yi, h), (xi, -yi, h), (xi, yi, h), (-xi, yi, h)]
    t = _quad(o[0], o[3], o[2], o[1]) + _quad(i[0], i[1], i[2], i[3])
    for a, b in ((0, 1), (1, 2), (2, 3), (3, 0)):
        t += _quad(o[a], o[b], o[b + 4], o[a + 4]) + _quad(i[b], i[a], i[a + 4], i[b + 4])
        t += _quad(o[a + 4], o[b + 4], i[b + 4], i[a + 4])
    return t


def _lathe(prof, seg=48):
    tris = []
    for k in range(seg):
        a0, a1 = 2 * math.pi * k / seg, 2 * math.pi * (k + 1) / seg
        for (r0, z0), (r1, z1) in zip(prof, prof[1:] + prof[:1]):
            P0, P1 = (r0 * math.cos(a0), r0 * math.sin(a0), z0), (r0 * math.cos(a1), r0 * math.sin(a1), z0)
            Q0, Q1 = (r1 * math.cos(a0), r1 * math.sin(a0), z1), (r1 * math.cos(a1), r1 * math.sin(a1), z1)
            if r0 > 0 and r1 > 0:
                tris += [(P0, Q0, Q1), (P0, Q1, P1)]
            elif r1 > 0:
                tris.append((P0, Q0, Q1))
            elif r0 > 0:
                tris.append((P0, Q0, P1))
    return tris


def _feature(f):
    shape = f["shape"]
    if shape == "box":
        t = _box(f["w"], f["d"], f["h"])
    elif shape == "cylinder":
        r = f["d"] / 2
        t = _lathe([(0, 0), (r, 0), (r, f["h"]), (0, f["h"])])
    elif shape == "dome":
        r, n = f["d"] / 2, 10
        t = _lathe([(0, 0)] + [(r * math.cos(math.pi / 2 * k / n), r * math.sin(math.pi / 2 * k / n)) for k in range(n)] + [(0, r)])
    else:
        raise ValueError(f"unknown shape {shape}")
    axis, sign = f.get("axis", "z"), -1 if f.get("flip") else 1
    def place(v):
        u, w_, h_ = v[0], v[1], v[2] * sign
        x, y, z = {"z": (u, w_, h_), "y": (u, h_, w_), "x": (h_, u, w_)}[axis]
        return (x + f.get("x", 0), y + f.get("y", 0), z + f.get("z", 0))
    return [tuple(place(v) for v in tri) for tri in t]


def solids(p):
    """List of (label, triangles): the main body first, then each feature."""
    if "main" not in p:                                   # original flashlight-tube parameters
        return [("body", triangles(p))]
    m = p["main"]
    if m["kind"] == "tube":
        body = triangles({"body_outer_d_mm": m["outer_d_mm"], "head_outer_d_mm": m.get("head_outer_d_mm", m["outer_d_mm"]),
                          "wall_mm": m["wall_mm"], "body_len_mm": m["len_mm"], "head_len_mm": m.get("head_len_mm", 0.01)})
    else:
        body = _open_box(m["w_mm"], m["d_mm"], m["h_mm"], m["wall_mm"])
    return [("body", body)] + [(f.get("label", f["shape"]), _feature(f)) for f in p.get("features", [])]


def write_stl_solids(p, path):
    tris = [t for _, ts in solids(p) for t in ts]
    with open(path, "wb") as f:
        f.write(b"GadgetForge enclosure".ljust(80, b" "))
        f.write(struct.pack("<I", len(tris)))
        for a, b, c in tris:
            f.write(struct.pack("<12fH", 0, 0, 0, *a, *b, *c, 0))
    return len(tris)


def bbox(tris):
    xs = [v for t in tris for v in t]
    return [min(v[i] for v in xs) for i in range(3)], [max(v[i] for v in xs) for i in range(3)]


def check_general(p, bom, catalogue, t):
    """Fit, printability and attachment checks for a 'main + features' enclosure."""
    m, problems = p["main"], []
    parts = [(catalogue.get(l.get("partId")) or {}).get("dims") for l in bom for _ in range(l.get("qty", 1))]
    parts = [d for d in parts if d]
    w = m["wall_mm"]
    if not (t["min_wall_mm"] <= w <= t["max_wall_mm"]):
        problems.append(f"wall {w} mm outside {t['min_wall_mm']}-{t['max_wall_mm']} mm (printable)")
    if m["kind"] == "tube":
        need = requirements(bom, catalogue)
        old = {"body_outer_d_mm": m["outer_d_mm"], "head_outer_d_mm": m.get("head_outer_d_mm", m["outer_d_mm"]), "wall_mm": w,
               "body_len_mm": m["len_mm"], "head_len_mm": m.get("head_len_mm", 0)}
        problems += [x for x in check(old, need, t)[0] if "wall" not in x]
    else:
        inner = sorted([m["w_mm"] - 2 * w, m["d_mm"] - 2 * w, m["h_mm"] - w], reverse=True)
        if parts:
            longest, widest = max(d["l"] for d in parts), max(d["d"] for d in parts)
            vol = sum(d["d"] * d["d"] * max(d["l"], 1) for d in parts)
            if inner[0] < max(longest, widest) + t["clearance_mm"]:
                problems.append(f"cavity longest side {inner[0]:.1f} mm < {max(longest, widest) + t['clearance_mm']:.1f} mm needed")
            if inner[2] < min(widest, 6) + t["clearance_mm"]:
                problems.append(f"cavity shortest side {inner[2]:.1f} mm is too shallow for the parts")
            if inner[0] * inner[1] * inner[2] < 1.6 * vol:
                problems.append(f"cavity volume {inner[0]*inner[1]*inner[2]/1000:.1f} cm3 < {1.6*vol/1000:.1f} cm3 needed for {len(parts)} parts")
    all_solids = solids(p)
    for label, tris in all_solids:
        if not watertight(tris):
            problems.append(f"{label} is not a closed solid")
    boxes = [(label, *bbox(tris)) for label, tris in all_solids]
    touch = lambda a, b: all(a[1][i] <= b[2][i] + 1 and b[1][i] <= a[2][i] + 1 for i in range(3))
    joined, grew = {0}, True
    while grew:                                            # flood from the body through touching solids
        grew = False
        for i in range(len(boxes)):
            if i not in joined and any(touch(boxes[i], boxes[j]) for j in joined):
                joined.add(i); grew = True
    for i, (label, _, _) in enumerate(boxes):
        if i not in joined:
            problems.append(f"feature '{label}' is not attached to the body or to any attached feature")
    glo, ghi = bbox([t for _, ts in all_solids for t in ts])
    size = [round(ghi[i] - glo[i], 1) for i in range(3)]
    if max(size) > t["max_total_len_mm"]:
        problems.append(f"overall size {size} mm exceeds the {t['max_total_len_mm']} mm print bed")
    return problems, size, len(parts)


def image_fit(size, bom, catalogue, t, wall):
    """Can the parts sit inside a shell of this outer size (mm)? The mesh came from a photo, so the
    check is on its bounding box: each part must fit the inner box on every axis, and the inner box
    must be at least 3.2x the parts' volume (a product shape fills roughly half of its box)."""
    parts = [(catalogue.get(l.get("partId")) or {}).get("dims") for l in bom for _ in range(l.get("qty", 1))]
    parts = [d for d in parts if d]
    inner = sorted((s - 2 * wall for s in size), reverse=True)
    problems = []
    if not (t["min_wall_mm"] <= wall <= t["max_wall_mm"]):
        problems.append(f"wall {wall} mm outside {t['min_wall_mm']}-{t['max_wall_mm']} mm (printable)")
    if max(size) > t["max_total_len_mm"]:
        problems.append(f"longest side {max(size):.0f} mm > {t['max_total_len_mm']} mm")
    for d in parts:
        need = sorted((d["l"], d["d"], d["d"]), reverse=True)
        if any(i < n + t["clearance_mm"] for i, n in zip(inner, need)):
            problems.append(f"a {need[0]:.0f} x {need[1]:.0f} mm part does not fit inside "
                            f"{inner[0]:.0f} x {inner[1]:.0f} x {inner[2]:.0f} mm")
            break
    vol = sum(d["d"] * d["d"] * d["l"] for d in parts)
    if min(inner) <= 0 or inner[0] * inner[1] * inner[2] < 3.2 * vol:
        problems.append("too small to hold the parts with room for wiring")
    return problems, len(parts)
