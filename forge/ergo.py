"""How a hardware designer lays a product out, as a search and not a rule.

A designer does not say "buttons go at the far end". They start from the person: how the thing is held, which digit
works each control and how often, where the eyes are. Then they try arrangements and weigh them: can the thumb reach
without strain, does it cross the screen on the way, does 'up' sit above 'down', is the buzzer under a palm, does the
cable run into a hand. No arrangement is perfect; the best trade wins and the reasons are written down.

This module does that with numbers. The use model comes from Steve's goal spec (`use`), or a plain default. Code
tries every way the breadboard can lie and every zone each part a person meets can go to, places each with the real
placer, and scores it. Archie gets the three best with their reasons, and may choose or move further; the body gate
scores the finished body with the same model, so nothing passes on a rule of thumb.

The hand numbers below are adult averages from general ergonomics practice, not measurements of this user. They are
in one table so they can be corrected in one place.
"""
import itertools
import json

from . import bench

HAND = {
    "thumb_rest_mm": (25.0, 50.0),     # from the base of the thumb, a thumb pad lands this far away without effort
    "thumb_max_mm": 70.0,              # beyond this it cannot reach without letting go
    "thumb_base_out_mm": 5.0,          # the base of the thumb sits this far outside the edge the hand grips
    "thumb_base_up": 0.3,              # and this share of the way up that edge from the side nearest the person
    "palm_mm": 22.0,                   # a palm covers this far in from the edge it grips
    "front_share": 0.4,                # standing on a surface, a finger comes over the front: this share of the depth is easy
    "one_hand_width_mm": 80.0,         # the widest thing one hand closes round
}
# Where the eyes are, in the product's own frame (z up from the surface it stands on, -y towards the person).
# Standing on a surface, the person sits in front of it and looks down at it: the angle of the line from the gadget
# to their eyes, above level. Held, they turn it to face them, but never perfectly: it must read this far off square.
EYES = {
    "front_up_deg": 25.0,              # a thing seen from the front: eyes this far above level (a monitor's neighbour)
    "above_up_deg": 60.0,              # a thing glanced down at on a desk: eyes this far above level, still in front
    "held_off_deg": 15.0,              # a held thing, or one seen from the side: readable this far off square, any way
}
OFTEN = {"constantly": 3.0, "often": 2.0, "rarely": 1.0}
GRIPS = ("two_hands", "one_hand", "none")
DIGITS = ("left_thumb", "right_thumb", "either_thumb", "finger")
WEIGH = {"reach": 1.0, "meaning": 1.5, "sight": 1.5, "sound": 0.7, "cable": 0.8, "shape": 0.6}
OUT_OF_REACH = 1.0                     # a control whose strain is at or past this cannot be used as the spec says
MEETS = ("press", "knob", "display", "light", "sound")


def use_model(spec, facts, names):
    """How the gadget is used: the spec's `use` if Steve gave one, else the plainest reading of the facts."""
    use = dict((spec or {}).get("use") or {})
    grip = use.get("grip") if use.get("grip") in GRIPS else ("two_hands" if "handheld" in facts else "none")
    given = {c["name"]: c for c in use.get("controls") or [] if c.get("name")}
    controls = {n: {"by": (given.get(n) or {}).get("by") if (given.get(n) or {}).get("by") in DIGITS
                    else ("either_thumb" if grip != "none" else "finger"),
                    "often": (given.get(n) or {}).get("often") if (given.get(n) or {}).get("often") in OFTEN else "often"} for n in names}
    return {"grip": grip, "controls": controls, "from": "the goal spec" if use else "a default: the spec does not say how it is used"}


def _face(top):
    """The two product axes that span the face the person works on: (across them, up for them)."""
    return (0, 2) if top == "-y" else (0, 1)


def _strain(d):
    lo, hi = HAND["thumb_rest_mm"]
    if d < lo:
        return (lo - d) / lo
    if d <= hi:
        return 0.0
    return (d - hi) / (HAND["thumb_max_mm"] - hi)


def _crosses(a, b, rect):
    """Does the straight line from a to b pass over the rectangle (r0, u0, r1, u1)?"""
    for i in range(1, 10):
        p = (a[0] + (b[0] - a[0]) * i / 10, a[1] + (b[1] - a[1]) * i / 10)
        if rect[0] < p[0] < rect[2] and rect[1] < p[1] < rect[3]:
            return True
    return False


def judge(things, bounds, top, usb_faces, use):
    """Score one arrangement in the product's frame (x across the person, -y towards them, z up).
    `things` is [{ref, kind, name, at: [x, y, z], size: [w, h]}]; `bounds` is the body's (low, high) corners.
    -> {total, terms: {reach, meaning, sight, sound, cable, shape}, controls: {name: {by, strain, mm}}, why: [..]}"""
    r, u = _face(top)
    lo, hi = bounds
    W, H = hi[r] - lo[r], hi[u] - lo[u]
    grip = use["grip"]
    base_u = lo[u] + HAND["thumb_base_up"] * H
    pivots = {"left_thumb": (lo[r] - HAND["thumb_base_out_mm"], base_u), "right_thumb": (hi[r] + HAND["thumb_base_out_mm"], base_u)}
    if grip == "one_hand":                      # held like a remote: one thumb, from the lower corner of either side
        pivots = {"left_thumb": (lo[r] - HAND["thumb_base_out_mm"], lo[u] + 0.25 * H), "right_thumb": (hi[r] + HAND["thumb_base_out_mm"], lo[u] + 0.25 * H)}
    pos = lambda t: (t["at"][r], t["at"][u])
    screens = [(pos(t)[0] - t["size"][0] / 2, pos(t)[1] - t["size"][1] / 2, pos(t)[0] + t["size"][0] / 2, pos(t)[1] + t["size"][1] / 2)
               for t in things if t["kind"] in ("display", "light")]
    terms = {k: 0.0 for k in WEIGH}
    why, controls = [], {}
    for t in [t for t in things if t["kind"] in ("press", "knob")]:
        c = use["controls"].get(t["name"]) or {"by": "either_thumb" if grip != "none" else "finger", "often": "often"}
        p = pos(t)
        if grip == "none" or c["by"] == "finger":
            depth = (p[1] - lo[u]) / H if H else 0
            strain = 0.0 if top == "-y" else max(0.0, (depth - HAND["front_share"]) / (1 - HAND["front_share"]))
            by, d = "finger", (p[1] - lo[u])
            if strain:
                why.append(f"{t['name']} is {depth:.0%} of the way back: a hand reaches over the gadget to press it")
        else:
            digits = ["left_thumb", "right_thumb"] if c["by"] == "either_thumb" else [c["by"]]
            by, d = min(((g, ((p[0] - pivots[g][0]) ** 2 + (p[1] - pivots[g][1]) ** 2) ** 0.5) for g in digits), key=lambda x: _strain(x[1]))
            strain = _strain(d)
            if strain >= OUT_OF_REACH:
                why.append(f"{t['name']} is {d:.0f} mm from the base of the {by.replace('_', ' ')}: out of reach without letting go")
            elif strain:
                why.append(f"{t['name']} is {d:.0f} mm from the base of the {by.replace('_', ' ')}: a stretch (easy is "
                           f"{HAND['thumb_rest_mm'][0]:.0f} to {HAND['thumb_rest_mm'][1]:.0f} mm)")
            if any(_crosses(pivots[by], p, s) for s in screens):
                terms["sight"] += OFTEN[c["often"]] / 2
                why.append(f"the {by.replace('_', ' ')} crosses the screen to reach {t['name']}")
        controls[t["name"]] = {"ref": t["ref"], "by": by, "strain": round(strain, 2), "mm": round(d, 1)}
        terms["reach"] += OFTEN[c["often"]] * min(strain, 2.0)
    at = {t["name"]: pos(t) for t in things if t["kind"] in ("press", "knob")}
    for a, b, axis, word in (("up", "down", 1, "above"), ("right", "left", 0, "to the right of")):
        if a in at and b in at:
            dx, dy = at[a][0] - at[b][0], at[a][1] - at[b][1]
            n = (dx * dx + dy * dy) ** 0.5 or 1.0
            along = (dy if axis else dx) / n                      # 1: just as its name says; 0: sideways to it; -1: reversed
            terms["meaning"] += (1 - along) / 2 * 2
            if along < -0.3:
                why.append(f"'{a}' is on the wrong side of '{b}': it reads backwards")
            elif along < 0.7:
                why.append(f"'{a}' and '{b}' sit {'side by side' if axis else 'one above the other'}, not {word} each other: the person has to learn them")
    for t in [t for t in things if t["kind"] == "display" and t.get("on_its_side")]:
        terms["sight"] += 3.0                  # the firmware is written before the body and is not told: this is close to ruled out
        why.append("the screen lies on its side to the person: the firmware would have to draw every picture turned a quarter turn")
    if grip != "none":
        for s in screens:
            mid = (s[0] + s[2]) / 2
            if min(mid - lo[r], hi[r] - mid) < HAND["palm_mm"]:
                terms["sight"] += 1.0
                why.append("the screen sits under a palm")
        for t in [t for t in things if t["kind"] == "sound"]:
            p = pos(t)
            if min(p[0] - lo[r], hi[r] - p[0]) < HAND["palm_mm"]:
                terms["sound"] += 1.0
                why.append("the buzzer sits under a palm and will be muffled")
    away = {"two_hands": {"+y": 0.0, "+z": 0.2, "-y": 0.7, "-z": 0.7, "+x": 1.0, "-x": 1.0},
            "one_hand": {"-y": 0.0, "-z": 0.0, "+y": 0.3, "+z": 0.3, "+x": 0.8, "-x": 0.8},
            "none": {"+y": 0.0, "+x": 0.3, "-x": 0.3, "-y": 1.0, "+z": 0.6, "-z": 1.0}}[grip]
    terms["cable"] = away.get(usb_faces, 0.5)
    if terms["cable"] >= 0.7:
        why.append({"two_hands": "the cable leaves into a hand or towards the person", "one_hand": "the cable leaves through the grip",
                    "none": "the cable leaves from the front or underneath"}[grip])
    if grip == "two_hands" and W < H:
        terms["shape"] = 0.6
        why.append("it is taller than it is wide: two hands hold it awkwardly")
    if grip == "one_hand" and (W > H or W > HAND["one_hand_width_mm"]):
        terms["shape"] = 0.6 + max(0.0, (W - HAND["one_hand_width_mm"]) / 40)
        why.append(f"it is {W:.0f} mm across the grip: one hand closes round about {HAND['one_hand_width_mm']:.0f} mm")
    total = sum(WEIGH[k] * v for k, v in terms.items())
    return {"total": round(total, 2), "terms": {k: round(v, 2) for k, v in terms.items()}, "controls": controls, "why": why}


def nominal_seat(conn, top, usb):
    """A seat for the breadboard centred on the product's origin, lying the given way."""
    L, Wd, T = conn["breadboard"]["size_mm"]
    a, b = bench.AXIS[usb], bench.AXIS[top]
    along, up = [abs(v) for v in a].index(1), [abs(v) for v in b].index(1)
    size = [0, 0, 0]
    size[along], size[up], size[3 - along - up] = L, T, Wd
    return {"min_mm": [-s / 2 for s in size], "max_mm": [s / 2 for s in size], "top_faces": top, "usb_end": usb}


def things_in_product(conn, names, point, direction):
    """What a person meets, from a dimensioned placement, taken into the product's frame."""
    out, seen = [], set()
    for ft in conn.get("features") or []:
        if ft["kind"] in MEETS:
            seen.add(ft["ref"])
            sz = ft["size_mm"]
            turned = direction(ft["axes"][0])[1] != "x"
            out.append({"ref": ft["ref"], "kind": ft["kind"], "name": names.get(ft["ref"], ft["ref"]), "at": point(ft["center_mm"]),
                        "size": [sz[1], sz[0]] if turned else list(sz[:2]), "on_its_side": turned and ft["kind"] == "display"})
    for p in conn["parts"]:                        # a screen with no drawing: its module's outline stands in for it
        if p.get("meets_a_person") in MEETS and p["ref"] not in seen and p.get("outline_mm"):
            a, b = p["outline_mm"]["min"], p["outline_mm"]["max"]
            turned = direction("+x")[1] != "x"
            sz = [b[0] - a[0], b[1] - a[1]]
            out.append({"ref": p["ref"], "kind": p["meets_a_person"], "name": names.get(p["ref"], p["ref"]),
                        "at": point([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, b[2]]), "size": [sz[1], sz[0]] if turned else sz,
                        "on_its_side": turned and p["meets_a_person"] == "display"})    # a module's picture runs along its pin row
    return out


def _bounds(conn, point, grow):
    from .gates_body import contents_box
    lo, hi = contents_box(conn)
    pts = [point([x, y, z]) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    return ([min(p[i] for p in pts) - grow for i in range(3)], [max(p[i] for p in pts) + grow for i in range(3)])


def options(design, board, breadboard, cat, spec, facts, seen_from, fixed=None, keep=3, limit=600):
    """The best ways to lay this gadget out, best first: [{moves, seat: {top_faces, usb_end}, score, why, placed}].
    Tries every way the breadboard can lie and every zone for each part a person meets; `fixed` holds wishes that
    are not to be changed."""
    from .gates_body import WRAP_MM, button_names
    names = button_names(design)
    use = use_model(spec, facts, sorted(set(names.values())))
    fixed = fixed or {}
    movable = []
    for p in design["parts"]:
        c = cat.get(p["partId"]) or {}
        if (c.get("interface") or {}).get("kind") in MEETS and "pins" in c and not c.get("adapter") and p["ref"] not in fixed:
            both = any(h == "both" for pin in c["pins"] for _, h in pin["at"])
            movable.append((p["ref"], [{"to": z} for z in bench.ZONES] if both else
                            [{"to": z, "half": h} for z in bench.ZONES for h in ("top", "bottom")]))
    while movable and _count(movable) > limit:      # too many to try: the widest choice loses its halves first
        ref, opts = max(movable, key=lambda m: len(m[1]))
        movable[movable.index((ref, opts))] = (ref, [{"to": z} for z in bench.ZONES] if len(opts) > 3 else opts[:1])
    top = {"front": "-y", "above": "+z"}.get(seen_from, "+z")
    ends = [d for d in bench.AXIS if not any(a and b for a, b in zip(bench.AXIS[d], bench.AXIS[top]))]
    found, seen = [], set()
    for combo in itertools.product(*[opts for _, opts in movable]) if movable else [()]:
        moves = {ref: m for (ref, _), m in zip(movable, combo)}
        conn, problems = bench.place(design, board, breadboard, cat, layout={"wishes": {**fixed, **moves}})
        if problems:
            continue
        key = json.dumps([(p["ref"], p["half"], p["col"]) for p in conn["parts"]])
        if key in seen:
            continue
        seen.add(key)
        conn = bench.dimension(conn, cat)
        for usb in ends:
            point, direction = bench.to_product(conn, nominal_seat(conn, top, usb))
            j = judge(things_in_product(conn, names, point, direction), _bounds(conn, point, WRAP_MM), top, direction("-x"), use)
            found.append({"moves": moves, "seat": {"top_faces": top, "usb_end": usb}, "score": j["total"], "terms": j["terms"],
                          "controls": j["controls"], "why": j["why"],
                          "placed": {p["ref"]: [p["half"], p["col"]] for p in conn["parts"]}})
    found.sort(key=lambda f: (f["score"], json.dumps(f["placed"]), f["seat"]["usb_end"]))
    best, shown = [], set()
    for f in found:                                  # the best few that differ in more than name
        k = (json.dumps(f["placed"]), f["seat"]["usb_end"])
        if k not in shown:
            shown.add(k)
            best.append(f)
        if len(best) == keep:
            break
    return {"use": use, "tried": len(found), "options": best}


def _count(movable):
    n = 1
    for _, opts in movable:
        n *= len(opts)
    return n


def eye_lines(grip, seen_from, n, u, v):
    """Unit vectors from a thing a person looks at towards their eyes, in the product frame, with what each is called.
    `n` is the way the thing faces; `u`, `v` span its face."""
    import math
    import numpy as np
    n, u, v = (np.array(a, float) for a in (n, u, v))
    if grip == "none" and seen_from in ("front", "above"):
        up = math.radians(EYES["front_up_deg" if seen_from == "front" else "above_up_deg"])
        e = np.array([0.0, -math.cos(up), math.sin(up)])
        return [(e, f"in front and {math.degrees(up):.0f} degrees above level, where someone sitting at it looks from")]
    t = math.radians(EYES["held_off_deg"])
    out = []
    for axis, names in ((u, ("one side", "the other side")), (v, ("one end", "the other end"))):
        for sign, name in zip((1, -1), names):
            e = n * math.cos(t) + sign * axis * math.sin(t)
            out.append((e / np.linalg.norm(e), f"{EYES['held_off_deg']:.0f} degrees off square towards {name}"))
    return out
