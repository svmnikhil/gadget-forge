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
