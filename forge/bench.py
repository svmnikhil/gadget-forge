"""Benchtop V1 electrical design: a dev board on a breadboard.

The agent supplies the LOGICAL design (parts, nets, pin modes, firmware). This module does the rest in
code: it places the parts on the breadboard, routes jumper wires, and checks the result the way an
engineer would before powering it: pins and modes, shorts, floating inputs, current per pin and per rail,
and that the physical wiring really implements the declared nets.
"""
import itertools
import json
import re
from pathlib import Path

from . import sim
from .tray import bench_parts

BOARD_REF = "U1"
TOP_ROWS, BOTTOM_ROWS = "abcde", "fghij"
BOARD_ROWS = ("c", "g")                      # a 0.6 in wide board straddling the gap sits in rows c and g
PART_ROW = {"top": "c", "bottom": "h"}
FREE = {"top": {"board": "ab", "open": "abde"}, "bottom": {"board": "hij", "open": "fgij"}}
RAILS = ("T+", "T-", "B+", "B-")
PALETTE = ["#e0a100", "#1f8f4e", "#2f6fd0", "#8a4fc7", "#e0662a", "#12a3a3", "#c2378f", "#6b7a14"]
GPIO_OUT_OHMS, PULLUP_OHMS = 25.0, 35000.0
OUT_MODES, IN_MODES = {"dout", "pwm"}, {"din", "din_pullup", "adc"}
MODE_CAP = {"dout": "dout", "pwm": "pwm", "din": "din", "din_pullup": "din", "adc": "adc", "i2c": "i2c",
            "spi": "spi", "uart": "uart"}


def strip_of(hole):
    """'c12' -> 't12', 'h3' -> 'b3', 'T+7' -> 'T+'. Holes in one strip are joined inside the breadboard."""
    if hole[:2] in RAILS:
        return hole[:2]
    return ("t" if hole[0] in TOP_ROWS else "b") + hole[1:]


def split_pin(p):
    ref, _, name = p.partition(".")
    return ref, name


# ---- placement and routing (code, not the model) ----------------------------------------------------

def place(design, board, breadboard, catalogue, gap=1, layout=None):
    """-> (connections dict, problems). Deterministic: the same design always gets the same layout. Each part goes in
    the first columns where its pins have their own strips and its body, at its real size, touches no other body.
    Parts are spaced a column apart for room to work; when that does not fit, they are packed closer. `layout` is
    {"wishes": {ref: {"to": "usb_end" | "middle" | "far_end", "half": "top" | "bottom"}}, "kinds": {"press": "far_end"}}:
    where a part goes along the breadboard, by its reference (Archie's wish) or by what a person does with it (policy)."""
    if gap:
        out, problems = _place(design, board, breadboard, catalogue, 1, layout)
        if any("is full" in p for p in problems):
            return _place(design, board, breadboard, catalogue, 0, layout)
        return out, problems
    return _place(design, board, breadboard, catalogue, 0, layout)


FINGER_MM = 10.0        # a pressed or turned part keeps this much of the board's length to itself, for the fingertip
BODY_SLACK_MM = 0.3     # legs bend: two bodies may be drawn this far into each other and still seat
ZONES = ("usb_end", "middle", "far_end")


def body_rect(cat, half, pin_cols, flipped=False):
    """The space a part's body takes over the breadboard, as (x0, y0, x1, y1) in millimetres on the hole grid: x is
    (column - 1) x 2.54, y is the row's place x 2.54 (ROW_AT). None when its size is not known or it hangs on a cable.
    A discrete part sits centred over its pins; a module lies flat from its pin row out towards the board's edge."""
    box = cat.get("footprint_mm") or (cat.get("mech") or {}).get("bbox")
    if not box or cat.get("adapter") or cat.get("on_leads"):      # on a cable or its own leads: no place on the breadboard
        return None
    lo, hi = (min(pin_cols) - 1) * PITCH, (max(pin_cols) - 1) * PITCH
    if is_module(cat) and half in ("top", "bottom"):
        L, Wd = box[0], box[1]
        row = ROW_AT[PART_ROW[half]] * PITCH
        x = (hi + 1.27 - L, hi + 1.27) if flipped else (lo - 1.27, lo - 1.27 + L)
        y = (row + 1.27 - Wd, row + 1.27) if half == "top" else (row - 1.27, row - 1.27 + Wd)
        return (x[0], y[0], x[1], y[1])
    cx = (lo + hi) / 2
    cy = (9.0 if half == "both" else ROW_AT[PART_ROW[half]]) * PITCH
    m = (cat.get("model") or {}).get("rect_mm")
    along, across = max(box[0], box[1]), min(box[0], box[1])
    if m:
        # the fitted 3D model says where the body sits about its holes and which way its long side runs (its y runs
        # up the page); the datasheet says how big it is, since a model's outline also takes in its bent leads
        if m[2] - m[0] < m[3] - m[1]:
            along, across = across, along
        cx, cy = cx + (m[0] + m[2]) / 2, cy - (m[1] + m[3]) / 2
    x0, y0, x1, y1 = cx - along / 2, cy - across / 2, cx + along / 2, cy + across / 2
    if (cat.get("interface") or {}).get("kind") in ("press", "knob") and x1 - x0 < FINGER_MM:
        x0, x1 = cx - FINGER_MM / 2, cx + FINGER_MM / 2
    return (x0, y0, x1, y1)


def _touch(a, b, slack=BODY_SLACK_MM):
    return a[0] < b[2] - slack and b[0] < a[2] - slack and a[1] < b[3] - slack and b[1] < a[3] - slack


def board_rect(n):
    """The dev board's own body: over columns 1 to n, from just outside pin row c to just outside pin row g."""
    return (-PITCH, ROW_AT[BOARD_ROWS[0]] * PITCH - 1.5, (n - 1) * PITCH + 1.5, ROW_AT[BOARD_ROWS[1]] * PITCH + 1.5)


def _place(design, board, breadboard, catalogue, gap, layout=None):
    problems = []
    cols = breadboard["strips"]["columns"]
    n = board["mech"]["header"]["pins_per_row"]
    pin_hole = {}
    for p in board["pins"]:
        pin_hole[f"{BOARD_REF}.{p['name']}#{p['row']}{p['index']}"] = f"{BOARD_ROWS[0] if p['row'] == 'A' else BOARD_ROWS[1]}{1 + p['index']}"
    used = {}                                              # hole -> what occupies it
    board_holes = {}                                       # 'U1.GND' -> [holes] (GND and RST appear twice)
    for key, hole in pin_hole.items():
        name = key.split("#")[0]
        board_holes.setdefault(name, []).append(hole)
        used[hole] = name
    under_board = set(range(1, n + 1))
    layout = layout or {}
    wishes = layout.get("wishes") or {}

    parts_out, first = [], n + 2
    taken = {"top": set(), "bottom": set()}                # columns whose strip a part's pin is already in
    rects = [("the board", board_rect(n))]
    end_mm = (cols - 1) * PITCH + 3.0                      # the breadboard's far end
    straddles = lambda pt: any(h == "both" for pin in (catalogue.get(pt["partId"]) or {}).get("pins", []) for _, h in pin["at"])
    for part in sorted(design["parts"], key=lambda pt: not straddles(pt)):
        cat = catalogue.get(part["partId"])
        if not cat or "pins" not in cat:
            continue
        width = max(dc for pin in cat["pins"] for dc, _ in pin["at"]) + 1
        both = any(h == "both" for pin in cat["pins"] for _, h in pin["at"])
        wish = dict(wishes.get(part["ref"]) or {})
        kind = (cat.get("interface") or {}).get("kind")
        if "to" not in wish and (layout.get("kinds") or {}).get(kind):
            wish["to"] = layout["kinds"][kind]
        halves = ["top"] if both else [wish["half"]] if wish.get("half") in ("top", "bottom") else ["top", "bottom"]
        # pins are recorded as seen from the side a person sees, pins along the bottom edge, left to right. A module
        # lies face up reaching away from the centre: in the top half that keeps the order, in the bottom half it
        # is turned round, so its columns run the other way
        spots = []                                         # every place its pins and its body are free
        for half in halves:
            flip = (not both) and half == "bottom" and is_module(cat)
            for start in range(first, cols - width + 2):
                pin_cols = [start + ((width - 1 - dc) if flip else dc) for pin in cat["pins"] for dc, _ in pin["at"]]
                near = {c + g for c in pin_cols for g in range(-gap, gap + 1)}       # a strip joins its five holes: one pin each
                if any(c in taken[h] for h in (("top", "bottom") if both else (half,)) for c in near):
                    continue
                rect = body_rect(cat, "both" if both else half, pin_cols, flip)
                if rect and any(_touch(rect, r) for _, r in rects):
                    continue
                spots.append((start, half, flip, rect))
        if not spots:
            problems.append(f"{part['ref']} does not fit: the {breadboard['name']} is full")
            continue
        inside = [sp for sp in spots if not sp[3] or sp[3][2] <= end_mm] or spots      # past the far end only if nowhere else
        mid = (first + cols - width + 1) / 2
        rank = {"far_end": lambda sp: (-sp[0], sp[1] != "top"), "middle": lambda sp: (abs(sp[0] - mid), sp[1] != "top")}
        start, half, flip, rect = min(inside, key=rank.get(wish.get("to"), lambda sp: (sp[0], sp[1] != "top")))
        holes = {}
        for pin in cat["pins"]:
            hs = []
            for dc, h in pin["at"]:
                col = start + ((width - 1 - dc) if flip else dc)
                hs += [f"e{col}", f"f{col}"] if h == "both" else [f"{PART_ROW[half]}{col}"]
            holes[pin["name"]] = hs
            for h in hs:
                used[h] = f"{part['ref']}.{pin['name']}"
        for h in (("top", "bottom") if both else (half,)):
            taken[h] |= {int(x[1:]) for hs in holes.values() for x in hs}
        if rect:
            rects.append((part["ref"], rect))
        parts_out.append({"ref": part["ref"], "partId": part["partId"], "name": cat["name"], "value": part.get("value"),
                          "half": "both" if both else half, "col": start, "pins": holes, "shape3d": cat.get("shape3d"),
                          **({"flipped": True} if flip else {}), **({"placed_for": wish} if wish else {})})
        # a module lying over the board covers the holes between its pins and the edge: no jumper goes under it
        if is_module(cat) and not cat.get("adapter") and not both and rect:
            for c in range(max(1, int(rect[0] // PITCH) + 1), min(cols, int(rect[2] // PITCH) + 1) + 1):
                for r in (("a", "b", "T+", "T-") if half == "top" else ("i", "j", "B-", "B+")):
                    used.setdefault(f"{r}{c}", f"under {part['ref']}")

    holes_of = dict(board_holes)
    for p in parts_out:
        for name, hs in p["pins"].items():
            holes_of[f"{p['ref']}.{name}"] = hs

    def free_hole(strip):
        if strip in RAILS:
            return None
        half, col = ("top" if strip[0] == "t" else "bottom"), int(strip[1:])
        rows = FREE[half]["board" if col in under_board else "open"]
        for r in rows:
            h = f"{r}{col}"
            if h not in used:
                return h
        return None

    def rail_hole(rail, near):
        col = min(max(near, 1), cols)
        while f"{rail}{col}" in used and col < cols:
            col += 1
        while f"{rail}{col}" in used and col > 1:
            col -= 1
        return f"{rail}{col}"

    wires, nets_out, colour_i = [], [], 0

    def wire(a, b, net, colour):
        used[a], used[b] = f"wire:{net}", f"wire:{net}"
        wires.append({"id": f"W{len(wires) + 1}", "from": a, "to": b, "net": net, "colour": colour})

    rails_in_use = {}
    for net in design["nets"]:
        names = [p for p in net["pins"] if p in holes_of]
        kind = "5V" if f"{BOARD_REF}.5V" in names else "GND" if f"{BOARD_REF}.GND" in names else None
        colour = {"5V": "#d22f27", "GND": "#1d1d1d"}.get(kind)
        if colour is None:
            colour, colour_i = PALETTE[colour_i % len(PALETTE)], colour_i + 1
        nets_out.append({"name": net["name"], "pins": net["pins"], "purpose": net.get("purpose", ""), "colour": colour,
                         "kind": kind or "signal"})
        # one strip per member pin; a board pin that exists twice (GND) uses whichever copy is on the needed half
        strips = []
        for p in names:
            for s in dict.fromkeys(strip_of(h) for h in holes_of[p]):
                strips.append((p, s))
        if kind:
            sign = "+" if kind == "5V" else "-"
            src_pin = f"{BOARD_REF}.{kind}"
            src = {strip_of(h)[0]: strip_of(h) for h in holes_of.get(src_pin, [])}     # the board's own strips, by half
            need = []                                      # one strip per part pin (a straddling pin is one node)
            for p in names:
                if p != src_pin:
                    need.append((p, strip_of(holes_of[p][0])))
            halves = list(dict.fromkeys(s[0] for _, s in need))
            feed = {}
            for h in halves:                               # bring the rail on this half up from the board
                rail = ("T" if h == "t" else "B") + sign
                if h in src:
                    a = free_hole(src[h])
                    if a:
                        wire(a, rail_hole(rail, int(src[h][1:])), net["name"], colour)
                        feed[h] = True
            for h in halves:
                if h in feed:
                    continue
                other = "b" if h == "t" else "t"
                rail, orail = ("T" if h == "t" else "B") + sign, ("T" if other == "t" else "B") + sign
                if other not in feed and other in src:
                    a = free_hole(src[other])
                    if a:
                        wire(a, rail_hole(orail, int(src[other][1:])), net["name"], colour)
                        feed[other] = True
                if other in feed:
                    wire(rail_hole(orail, cols), rail_hole(rail, cols), net["name"], colour)
                    feed[h] = True
                else:
                    problems.append(f"could not bring {kind} to the {'top' if h == 't' else 'bottom'} rail")
            for p, s_ in need:
                a = free_hole(s_)
                if a is None:
                    problems.append(f"no free hole left next to {p} for the {kind} wire")
                    continue
                wire(a, rail_hole(("T" if s_[0] == "t" else "B") + sign, int(s_[1:])), net["name"], colour)
        else:
            chain = list(dict.fromkeys(s for _, s in strips))
            merged = set()                                 # a part pin that straddles the gap already joins two strips
            for p in names:
                ss = list(dict.fromkeys(strip_of(h) for h in holes_of[p]))
                for x in ss[1:]:
                    merged.add(frozenset((ss[0], x)))
            for a_s, b_s in zip(chain, chain[1:]):
                if frozenset((a_s, b_s)) in merged:
                    continue
                a, b = free_hole(a_s), None
                if a:
                    used[a] = "hold"
                    b = free_hole(b_s)
                if not a or not b:
                    problems.append(f"no free hole left to wire net {net['name']}")
                    continue
                wire(a, b, net["name"], colour)

    out = {"schema": 1, "board": {"ref": BOARD_REF, "partId": board["partId"], "name": board["name"], "col": 1, "rows": list(BOARD_ROWS),
                                  "pins": board_holes},
           "breadboard": {"partId": breadboard["partId"], "name": breadboard["name"], "columns": cols},
           **({"layout": layout} if layout else {}),
           "parts": parts_out, "nets": nets_out, "wires": wires, "pinModes": design.get("pin_modes", []),
           "bringup": design.get("bringup", [])}
    return out, problems


def physical_nets(conn):
    """Recompute, from holes alone, which pins are electrically joined on the breadboard."""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        parent[find(a)] = find(b)

    pins, seen_holes, clashes = {}, {}, []
    for name, hs in conn["board"]["pins"].items():
        pins[name] = hs
    for p in conn["parts"]:
        for name, hs in p["pins"].items():
            pins[f"{p['ref']}.{name}"] = hs
    for name, hs in pins.items():
        for h in hs:
            if h in seen_holes and seen_holes[h] != name:
                clashes.append(f"{name} and {seen_holes[h]} share hole {h}")
            seen_holes[h] = name
            union(f"pin:{name}", strip_of(h))
    for w in conn["wires"]:
        for h in (w["from"], w["to"]):
            if h in seen_holes:
                clashes.append(f"wire {w['id']} and {seen_holes[h]} share hole {h}")
            seen_holes[h] = w["id"]
        union(strip_of(w["from"]), strip_of(w["to"]))
    groups = {}
    for name in pins:
        groups.setdefault(find(f"pin:{name}"), set()).add(name)
    return [g for g in groups.values()], clashes


# ---- electrical model --------------------------------------------------------------------------------

def _elements(conn, catalogue, board, level, pressed, knob, light):
    """Linear and nonlinear elements for sim.solve with every output pin at `level`."""
    node = {}
    for net in conn["nets"]:
        for p in net["pins"]:
            node[p] = net["name"]
    nd = lambda p: node.setdefault(p, f"_nc_{p}")
    gnd, v5 = nd(f"{BOARD_REF}.GND"), nd(f"{BOARD_REF}.5V")
    lin, nonlin, leds, rlist = [("V", v5, gnd, 5.0, "rail5")], [], [], []
    if f"{BOARD_REF}.3V3" in node:
        lin.append(("V", nd(f"{BOARD_REF}.3V3"), gnd, 3.3, "rail3v3"))
    for m in conn["pinModes"]:
        pin = f"{BOARD_REF}.{m['pin']}"
        if pin not in node:
            continue
        if m["mode"] in OUT_MODES:
            drv = f"_drv_{m['pin']}"
            lin += [("V", drv, gnd, 5.0 if level == "high" else 0.0, f"pin:{m['pin']}"), ("R", drv, nd(pin), GPIO_OUT_OHMS)]
        elif m["mode"] == "din_pullup":
            lin.append(("R", v5, nd(pin), PULLUP_OHMS))
    for p in conn["parts"]:
        s = (catalogue.get(p["partId"]) or {}).get("sim")
        if not s:
            continue
        ref, t = p["ref"], s["type"]
        names = list(p["pins"])
        a, b = nd(f"{ref}.{names[0]}"), nd(f"{ref}.{names[-1]}")
        if t == "resistor":
            ohms = s.get("fixed_ohms") or max(sim.parse_value(p.get("value"), 0.0), 0.01)
            lin.append(("R", a, b, ohms))
            rlist.append((ref, a, b, ohms))
        elif t == "diode":
            nonlin.append(("DIODE", ref, nd(f"{ref}.A"), nd(f"{ref}.K"), s.get("vf", 0.35)))
        elif t == "load":
            lin.append(("R", a, b, s["ohms"]))
        elif t == "module":
            # a powered module: its worst-case draw, as a load between its own supply and ground pins
            lin.append(("R", nd(f"{ref}.{s['vcc']}"), nd(f"{ref}.{s['gnd']}"), s["ohms"]))
        elif t == "ldr":
            lin.append(("R", a, b, s["bright"] if light == "bright" else s["dark"]))
        elif t == "switch":
            if pressed:
                lin.append(("R", a, b, 0.01))
        elif t == "pot":
            w = nd(f"{ref}.{names[1]}")
            lin += [("R", a, w, knob * s["ohms"] + 1), ("R", w, b, (1 - knob) * s["ohms"] + 1)]
        elif t == "led":
            nonlin.append(("LED", ref, nd(f"{ref}.A"), nd(f"{ref}.K"), s.get("vf", 2.0), s.get("rd", 2.0)))
            leds.append(ref)
        elif t == "nmos":
            nonlin.append(("NMOS", ref, nd(f"{ref}.D"), nd(f"{ref}.G"), nd(f"{ref}.S"), s.get("vth", 2.0)))
        elif t == "battery":
            drv = f"_bat_{ref}"
            lin += [("V", drv, nd(f"{ref}.-"), s.get("v", 6.0), f"psu:{ref}"), ("R", drv, nd(f"{ref}.+"), s.get("r_int", 0.5))]
        elif t == "psu5":
            # external 5 V feed with its own current budget; small series R so load current flows from it,
            # not from the board's rail, when it powers a heavy branch directly
            drv = f"_psu_{ref}"
            lin += [("V", drv, nd(f"{ref}.-"), s.get("v", 5.0), f"psu:{ref}"), ("R", drv, nd(f"{ref}.+"), 0.05)]
    return lin, nonlin, leds, gnd, rlist


def operating_point(conn, catalogue, board, level, pressed=False, knob=0.5, light="bright"):
    lin, nonlin, leds, gnd, rlist = _elements(conn, catalogue, board, level, pressed, knob, light)
    for states in itertools.product(*[("on", "off")] * len(nonlin)):
        sol = sim.solve(lin, nonlin, states, gnd)
        if sol and sim.consistent(nonlin, states, *sol):
            V, I = sol
            return {"pin_mA": {k[4:]: abs(v) * 1000 for k, v in I.items() if k.startswith("pin:")},
                    "rail5_mA": abs(I.get("rail5", 0.0)) * 1000, "rail3v3_mA": abs(I.get("rail3v3", 0.0)) * 1000,
                    "psu_mA": {k[4:]: abs(v) * 1000 for k, v in I.items() if k.startswith("psu:")},
                    "res_w": {ref: (V.get(a, 0.0) - V.get(b, 0.0)) ** 2 / ohms for ref, a, b, ohms in rlist},
                    "led_mA": {r: max(I.get(f"led:{r}", 0.0), 0.0) * 1000 for r in leds}, "V": V,
                    "across_v": {ref: abs(V.get(a, 0.0) - V.get(b, 0.0)) for ref, a, b in _supplied(conn, catalogue)}}
    return None


def _supplied(conn, catalogue):
    """(ref, node, node) for every part that runs on a supply: a load across its two pins, a module across its own
    supply and ground pins."""
    node = {p: net["name"] for net in conn["nets"] for p in net["pins"]}
    nd = lambda p: node.get(p, f"_nc_{p}")
    out = []
    for p in conn["parts"]:
        s = (catalogue.get(p["partId"]) or {}).get("sim") or {}
        names = list(p["pins"])
        if s.get("type") == "load" and len(names) >= 2:
            out.append((p["ref"], nd(f"{p['ref']}.{names[0]}"), nd(f"{p['ref']}.{names[-1]}")))
        elif s.get("type") == "module":
            out.append((p["ref"], nd(f"{p['ref']}.{s['vcc']}"), nd(f"{p['ref']}.{s['gnd']}")))
    return out


def rated_volts(part, low_share=0.85, over=1.1):
    """The supply range a part's datasheet asks for, as (lowest, highest) volts, or None when it states none. A range
    is taken as written; a single rated figure ('5 V buzzer') allows the usual tolerance either side: it works down
    to `low_share` of it, quieter or dimmer, and must not see more than `over` times it."""
    v = (part.get("supply") or {}).get("v")
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return float(v[0]), float(v[1])
    kc = (part.get("datasheet") or {}).get("key_constraints") or {}
    raw = v if v is not None else next((kc[k] for k in ("v", "supply_v", "vcc", "v_supply", "rated_v") if k in kc), None)
    if raw is None:
        return None
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", str(raw))]
    if not nums:
        return None
    return (min(nums), max(nums)) if len(nums) > 1 else (nums[0] * low_share, nums[0] * over)


# ---- the gate ------------------------------------------------------------------------------------------

def check(design, conn, firmware, board, breadboard, catalogue, thresholds):
    """-> (checks, facts). Each check is {id, title, ok, detail}; the gate passes when every check is ok."""
    checks = []

    def add(cid, title, problems, detail_ok):
        checks.append({"id": cid, "title": title, "ok": not problems, "detail": "; ".join(problems) or detail_ok})

    bpins = {p["name"]: p for p in board["pins"]}
    part_by_ref = {p["ref"]: p for p in design["parts"]}

    # 1. parts
    probs, refs = [], [p["ref"] for p in design["parts"]]
    if len(set(refs)) != len(refs) or BOARD_REF in refs:
        probs.append(f"part references must be unique and must not reuse {BOARD_REF}")
    for p in design["parts"]:
        c = catalogue.get(p["partId"])
        if not c or not c.get("v1Allowed") or "pins" not in c:
            probs.append(f"{p['ref']}: '{p['partId']}' is not a V1 bench part in the catalogue")
        elif c.get("needsValue") and not sim.parse_value(p.get("value"), 0):
            probs.append(f"{p['ref']}: state a value (for example '220' or '10k')")
    cost = sum((catalogue.get(p["partId"]) or {}).get("unitCost1", 0) for p in design["parts"])
    if cost > thresholds["max_parts_cost"]:
        probs.append(f"parts cost {cost:.2f} exceeds {thresholds['max_parts_cost']:.2f} (board and breadboard not counted)"
                     + ("; that is the budget the goal spec states" if thresholds.get("budget_from")
                        else "; the goal spec states no parts budget, so this is the default limit"))
    unsourced = sorted({p["partId"] for p in design["parts"]
                        if not (catalogue.get(p["partId"], {}).get("datasheet") or {}).get("key_constraints")})
    # modules with named pin functions (parts found during a forge carry them): each pin must reach a board
    # pin that can do that job
    mprobs, net_of = [], {}
    for net in design["nets"]:
        for p in net["pins"]:
            net_of[p] = net
    def board_pins(net):
        return [bpins[split_pin(p)[1]] for p in (net or {}).get("pins", []) if split_pin(p)[0] == BOARD_REF and split_pin(p)[1] in bpins]
    for p in design["parts"]:
        c = catalogue.get(p["partId"]) or {}
        for pin in c.get("pins", []):
            fn = pin.get("fn")
            if not fn or fn == "other":
                continue
            where, net = f"{p['ref']}.{pin['name']}", net_of.get(f"{p['ref']}.{pin['name']}")
            names = [b["name"] for b in board_pins(net)]
            if fn == "ground" and "GND" not in names:
                mprobs.append(f"{where} is the part's ground and is not on the board's GND")
            elif fn == "power":
                lo, hi = (c.get("supply") or {}).get("v", [0, 99])
                rails = [v for n, v in (("5V", 5.0), ("3V3", 3.3)) if n in names]
                if not rails:
                    mprobs.append(f"{where} is the part's supply pin and is on neither 5V nor 3V3")
                elif not all(lo <= v <= hi for v in rails):
                    mprobs.append(f"{where} takes {lo}-{hi} V and is wired to {rails[0]} V")
            elif fn in ("i2c_sda", "i2c_scl"):
                want = fn[-3:]
                if not any(b.get("bus") == want or ("bus" not in b and "i2c" in b.get("caps", [])) for b in board_pins(net)):
                    mprobs.append(f"{where} is I2C {want.upper()} and is not on the board's {want.upper()} pin")
            elif fn == "analog_out" and not any("adc" in b.get("caps", []) for b in board_pins(net)):
                mprobs.append(f"{where} gives an analogue voltage and is not on a pin that can read one (ADC)")
            elif fn in ("digital_out", "digital_in", "pwm_in", "spi_mosi", "spi_miso", "spi_sck", "spi_cs") and not any("caps" in b for b in board_pins(net)):
                mprobs.append(f"{where} is a signal pin and is not on a board GPIO pin")
    add("module_pins", "Every module pin reaches a board pin that can do its job", mprobs, "module pins wired to capable board pins")

    add("sourced", "Every part has a source of truth (vendor listing and datasheet constraints)",
        [f"no source of truth for {', '.join(unsourced)}: record a vendor source and datasheet constraints in the catalogue before designing with it"] if unsourced else [],
        "all parts sourced" if not unsourced else "")
    add("parts", "Parts are off-the-shelf catalogue parts", probs, f"{len(refs)} parts, {cost:.2f} excluding the reusable board and breadboard")

    # 2. nets and pins
    probs, seen = [], {}
    for net in design["nets"]:
        if len(net["pins"]) < 2:
            probs.append(f"net {net['name']} has fewer than two pins")
        for p in net["pins"]:
            ref, name = split_pin(p)
            if ref == BOARD_REF:
                if name not in bpins:
                    probs.append(f"{p}: the {board['name']} has no pin '{name}'")
            else:
                c = catalogue.get((part_by_ref.get(ref) or {}).get("partId")) or {}
                if name not in [x["name"] for x in c.get("pins", [])]:
                    probs.append(f"{p}: no such part pin (valid: {[x['name'] for x in c.get('pins', [])]})" if ref in part_by_ref
                                 else f"{p}: no part with reference {ref}")
            if p in seen and seen[p] != net["name"]:
                probs.append(f"{p} is in two nets ({seen[p]} and {net['name']})")
            seen[p] = net["name"]
    for p in design["parts"]:
        for x in (catalogue.get(p["partId"]) or {}).get("pins", []):
            if f"{p['ref']}.{x['name']}" not in seen:
                probs.append(f"{p['ref']}.{x['name']} is not connected to anything")
    if f"{BOARD_REF}.GND" not in seen:
        probs.append(f"{BOARD_REF}.GND is not used: the circuit has no ground return")
    add("nets", "Every connection names a real pin and every part pin is wired", probs, f"{len(design['nets'])} nets, {len(seen)} pins")

    # 3. pin modes
    probs, modes = [], {m["pin"]: m["mode"] for m in design.get("pin_modes", [])}
    for pin, mode in modes.items():
        bp = bpins.get(pin)
        if not bp or "caps" not in bp:
            probs.append(f"{pin} is not a GPIO pin")
        elif mode not in MODE_CAP or MODE_CAP[mode] not in bp["caps"]:
            probs.append(f"{pin} cannot be used as {mode} (it supports {bp['caps']})")
        if bp and bp.get("reserved"):
            probs.append(f"{pin} is reserved ({bp['reserved']})")
    for p in seen:
        ref, name = split_pin(p)
        if ref == BOARD_REF and "caps" in bpins.get(name, {}) and name not in modes:
            probs.append(f"{p} is wired but has no pin mode")
    for pin in modes:
        if f"{BOARD_REF}.{pin}" not in seen:
            probs.append(f"{pin} has a pin mode but is not wired")
    add("pin_modes", "Each board pin is used for something it can do", probs, ", ".join(f"{k} {v}" for k, v in modes.items()) or "no GPIO used")

    # 4. shorts and contention
    probs = []
    for net in design["nets"]:
        names = {split_pin(p)[1] for p in net["pins"] if split_pin(p)[0] == BOARD_REF}
        supplies = names & {"5V", "3V3", "VIN", "GND"}
        if len(supplies) > 1:
            probs.append(f"net {net['name']} shorts {' to '.join(sorted(supplies))}")
        outs = [n for n in names if modes.get(n) in OUT_MODES]
        if len(outs) > 1:
            probs.append(f"net {net['name']} ties two outputs together ({', '.join(outs)})")
        if outs and supplies:
            probs.append(f"output {outs[0]} is wired straight to {sorted(supplies)[0]}")
    add("shorts", "No supply is shorted and no two outputs fight", probs, "none found")

    structural_ok = all(c["ok"] for c in checks)

    # 5. physical wiring implements the nets
    probs = []
    if conn is None:
        probs.append("no placement was produced")
    else:
        placed = {p["ref"] for p in conn["parts"]}
        probs += [f"{p['ref']} is not placed: the {breadboard['name']} is full" for p in design["parts"] if p["ref"] not in placed]
        groups, clashes = physical_nets(conn)
        probs += clashes[:4]
        want = {frozenset(n["pins"]) for n in design["nets"]}
        got = {frozenset(g) for g in groups if len(g) > 1}
        for g in got - want:
            inter = [w for w in want if w & g]
            probs.append("breadboard joins pins that the design keeps apart: " + ", ".join(sorted(g))[:160] if len(inter) != 1 or not g <= inter[0]
                         else "net is only partly wired: " + ", ".join(sorted(inter[0] - g))[:160])
        for w in want - got:
            if not any(w & g for g in got - want):
                probs.append("net is not wired on the breadboard: " + ", ".join(sorted(w))[:160])
    add("wiring", "The jumper wires on the breadboard implement exactly the declared nets", probs[:5],
        f"{len(conn['wires']) if conn else 0} jumper wires, {len(conn['parts']) if conn else 0} parts placed")

    facts = {"cost_parts": round(cost, 2)}
    # 6-8. currents, LED limiting, floating inputs (only meaningful on a structurally sound design)
    if structural_ok and conn is not None:
        lim = board["limits"]
        worst_pin, worst_rail, led_probs, cur_probs, leds_max, psu_max, res_w_max = {}, 0.0, [], [], {}, {}, {}
        across_max = {}
        solved = True
        for level, pressed, knob, light in itertools.product(("high", "low"), (False, True), (0.0, 1.0), ("bright", "dark")):
            op = operating_point(conn, catalogue, board, level, pressed, knob, light)
            if op is None:
                solved = False
                continue
            for k, v in op["pin_mA"].items():
                worst_pin[k] = max(worst_pin.get(k, 0), v)
            worst_rail = max(worst_rail, op["rail5_mA"] + sum(op["pin_mA"].values()) if level == "high" else op["rail5_mA"])
            for r, v in op["led_mA"].items():
                leds_max[r] = max(leds_max.get(r, 0), v)
            for r, v in op.get("psu_mA", {}).items():
                psu_max[r] = max(psu_max.get(r, 0), v)
            for r, v in op.get("res_w", {}).items():
                res_w_max[r] = max(res_w_max.get(r, 0), v)
            for r, v in op.get("across_v", {}).items():
                across_max[r] = max(across_max.get(r, 0), v)
        if not solved:
            cur_probs.append("the circuit has no consistent operating point in some state")
        for k, v in worst_pin.items():
            if v > lim["gpio_mA"]:
                cur_probs.append(f"{k} would carry {v:.0f} mA (limit {lim['gpio_mA']} mA per pin)")
        if sum(worst_pin.values()) > lim["total_gpio_mA"]:
            cur_probs.append(f"GPIO pins together would carry {sum(worst_pin.values()):.0f} mA (limit {lim['total_gpio_mA']} mA)")
        if worst_rail > lim["rail_5V_mA_usb"]:
            cur_probs.append(f"the 5 V rail would supply {worst_rail:.0f} mA (USB limit {lim['rail_5V_mA_usb']} mA): power the heavy branch from its own feed (psu-5v-2a)")
        for r, v in psu_max.items():
            mx = (catalogue[part_by_ref[r]["partId"]]["sim"]).get("max_mA", 2000)
            if v > mx:
                cur_probs.append(f"{r} would supply {v:.0f} mA (its limit is {mx} mA)")
        for r, w in res_w_max.items():
            rated = (catalogue[part_by_ref[r]["partId"]]["sim"]).get("max_w", 0.25)
            if w > rated * 0.8:                       # 20% derating: a resistor at its full rating runs hot
                cur_probs.append(f"{r} would dissipate {w:.2f} W (a {rated} W part, derated to {rated * 0.8:.1f} W): "
                                 "use res-power-5w or split the current")
        add("current", "No pin or rail is asked for more current than it can give", cur_probs,
            f"worst pin {max(worst_pin.values(), default=0):.1f} mA of {lim['gpio_mA']} mA; 5 V rail {worst_rail:.0f} mA of {lim['rail_5V_mA_usb']} mA"
            + "".join(f"; {r} {v:.0f} mA of its own feed" for r, v in psu_max.items()))
        for r, v in leds_max.items():
            mx = (catalogue[part_by_ref[r]["partId"]]["sim"]).get("max_mA", 20)
            if v > mx:
                led_probs.append(f"{r} would run at {v:.0f} mA (max {mx} mA): add or increase its series resistor")
            elif v < 0.5:
                led_probs.append(f"{r} never lights in any state ({v:.2f} mA): check its direction and what drives it")
        # power protection and supply-voltage routing (batteries and feeds are big current sources)
        prot_probs = []
        net_of = lambda pin: next((n for n in design["nets"] if pin in n["pins"]), None)
        ref_part = lambda pin: part_by_ref.get(pin.split(".")[0])
        srcs = [p for p in design["parts"] if (catalogue[p["partId"]].get("sim") or {}).get("type") in ("battery", "psu5")]
        for sp in srcs:
            st = (catalogue[sp["partId"]]["sim"])
            plus = f"{sp['ref']}.+"
            net = net_of(plus)
            others = [x for x in (net["pins"] if net else []) if x != plus]
            fuses = [x for x in others if (ref_part(x) and catalogue[ref_part(x)["partId"]].get("category") == "protection"
                                           and catalogue[ref_part(x)["partId"]]["sim"].get("fixed_ohms"))]
            if not others or len(fuses) != len(others):
                prot_probs.append(f"{sp['ref']}'s + lead must go through a PTC fuse before anything else "
                                  f"(it can source {st.get('max_mA', 2000)} mA into a fault)")
                reach = set()
            else:
                # walk through series protection parts to what the source actually feeds
                seen, frontier, reach = {net["name"]}, list(fuses), set()
                while frontier:
                    pin = frontier.pop()
                    pr = ref_part(pin)
                    other_pin = next((f"{pr['ref']}.{nm}" for pins in [catalogue[pr["partId"]]["pins"]]
                                      for nm in [x["name"] for x in pins] if f"{pr['ref']}.{nm}" != pin), None)
                    n2 = net_of(other_pin)
                    if not n2 or n2["name"] in seen:
                        continue
                    seen.add(n2["name"])
                    for x in n2["pins"]:
                        if x == other_pin: continue
                        xp = ref_part(x)
                        if x.startswith("U1."):
                            reach.add(x)
                        elif xp and catalogue[xp["partId"]].get("category") == "protection":
                            frontier.append(x)
                        else:
                            reach.add(x)
                fh = sim.parse_value(next((p.get("value") for p in design["parts"] if p["ref"] == fuses[0].split(".")[0]), None), 0.0)
                draw = psu_max.get(sp["ref"], 0.0)
                if fh and draw and fh * 1000 < draw * 1.05:
                    prot_probs.append(f"{sp['ref']}'s fuse holds {fh} A but the branch draws {draw:.0f} mA: it would trip in normal use")
                if fh and fh * 1000 > st.get("max_mA", 2000):
                    prot_probs.append(f"{sp['ref']}'s fuse ({fh} A hold) exceeds what the source can deliver: it would never trip")
            v = st.get("v", 5.0)
            if "U1.VIN" in reach:
                lo, hi = lim.get("vin_v", [6, 12])
                if not (lo <= v <= hi):
                    prot_probs.append(f"{sp['ref']} puts {v} V on VIN (the regulator wants {lo}-{hi} V)")
            if "U1.5V" in reach:
                lo, hi = lim.get("pin5v_v", [4.75, 5.25])
                if not (lo <= v <= hi):
                    prot_probs.append(f"{sp['ref']} puts {v} V on the 5 V pin (unregulated input must stay {lo}-{hi} V): feed VIN instead")
        if srcs:
            add("power_protection", "Every supply is fused and lands on a pin that can take its voltage", prot_probs,
                "; ".join(f"{p['ref']} fused" for p in srcs) if not prot_probs else "")
        # every load and module gets the voltage its datasheet asks for, through whatever is in series with it
        sup_probs, sup_ok = [], []
        for r, got in across_max.items():
            rng = rated_volts(catalogue[part_by_ref[r]["partId"]], thresholds.get("min_supply_share", 0.85))
            if not rng:
                continue
            lo, hi = rng
            want = f"{lo:g} to {hi:g} V"
            if got < lo - 0.05:
                sup_probs.append(f"{r} gets {got:.1f} V at most; its datasheet asks for {want}. Whatever is in series with it "
                                 "(a resistor, the pin's own resistance, a diode) takes the rest, and it runs weak or not at "
                                 "all: drive it straight from a pin if its current is within the pin's limit, otherwise "
                                 "switch it from the supply rail with a transistor")
            elif got > hi + 0.05:
                sup_probs.append(f"{r} gets {got:.1f} V; its datasheet allows {want}: feed it from a rail within that range")
            else:
                sup_ok.append(f"{r} {got:.1f} V")
        if sup_probs or sup_ok:
            add("supply_volts", "Every load and module gets the voltage its datasheet asks for", sup_probs, ", ".join(sup_ok))
        add("leds", "Every LED is current-limited and can light", led_probs,
            ", ".join(f"{r} {v:.1f} mA" for r, v in leds_max.items()) or "no LEDs")
        if thresholds.get("min_lumens"):
            need = float(thresholds["min_lumens"])
            lm = 0.0
            for r, v in leds_max.items():
                s = catalogue[part_by_ref[r]["partId"]]["sim"]
                if s.get("lumens_typ"):
                    lm += s["lumens_typ"] * min(v / s.get("at_mA", 20), 1.2)
            lm_probs = []
            if lm < need:
                best = max((p for p in catalogue.values() if (p.get("sim") or {}).get("lumens_typ")),
                           key=lambda p: p["sim"]["lumens_typ"], default=None)
                hint = (f"; the strongest bench emitter is {best['partId']} (~{best['sim']['lumens_typ']} lm at "
                        f"{best['sim'].get('at_mA', 20)} mA)" if best else "")
                if best and best["sim"]["lumens_typ"] < need:
                    hint = f"; no bench part reaches {need:.0f} lm - tell the user which part to order instead of substituting"
                lm_probs.append(f"the lit emitters reach ~{lm:.0f} lm of the {need:.0f} lm the spec requires{hint}")
            add("light_output", "The light output meets the spec's lumen requirement", lm_probs,
                f"~{lm:.0f} lm of {need:.0f} lm required")
            facts["lumens_est"] = round(lm, 1)
        float_probs = []
        for pin, mode in modes.items():
            if mode not in ("din", "adc"):
                continue
            op = operating_point(conn, catalogue, board, "low", False, 0.5, "bright")
            net = next((n["name"] for n in design["nets"] if f"{BOARD_REF}.{pin}" in n["pins"]), None)
            if op is None or net is None:
                continue
            driven = False                      # a module's output pin drives the node; the solver does not model it
            for q in next(n["pins"] for n in design["nets"] if n["name"] == net):
                r_, name_ = split_pin(q)
                cpart = catalogue.get((part_by_ref.get(r_) or {}).get("partId")) or {}
                if any(x["name"] == name_ and x.get("fn") in ("analog_out", "digital_out") for x in cpart.get("pins", [])):
                    driven = True
            if driven:
                continue
            # float test: pull the node weakly both ways; a driven node barely moves
            hi = _probe(conn, catalogue, board, net, 5.0)
            lo = _probe(conn, catalogue, board, net, 0.0)
            if hi is not None and lo is not None and hi - lo > 2.5:
                float_probs.append(f"{pin} floats when nothing is pressed: use mode din_pullup or add a resistor to 5V or GND")
        add("inputs", "No input is left floating", float_probs, "all inputs are driven or pulled")
        facts.update({"worst_pin_mA": round(float(max(worst_pin.values(), default=0)), 1), "rail5_mA": int(round(float(worst_rail))),
                      "led_mA": {k: round(float(v), 1) for k, v in leds_max.items()},
                      "pin_mA": {k: round(float(v), 1) for k, v in worst_pin.items()}})

    # 9. firmware, when a sketch is given (it has its own gate; see firmware_check)
    if firmware is not None:
        checks.append(firmware_check(design, firmware, board))
    return checks, facts


def firmware_check(design, firmware, board):
    """Static check of a sketch against the wiring it runs on: one {id, title, ok, detail}."""
    bpins = {p["name"]: p for p in board["pins"]}
    modes = {m["pin"]: m["mode"] for m in design.get("pin_modes", [])}
    probs = []
    if not re.search(r"void\s+setup\s*\(", firmware or "") or not re.search(r"void\s+loop\s*\(", firmware or ""):
        probs.append("the sketch needs setup() and loop()")
    if "i2c" in modes.values() and not re.search(r"\bWire\b", firmware or ""):
        probs.append("a pin is in i2c mode but the sketch never uses the Wire library")
    for pin, mode in modes.items():
        if mode == "i2c":
            continue                 # bus pins are driven through the Wire library, not named in the sketch
        num = str(bpins[pin]["gpio"]) if pin in bpins and "gpio" in bpins[pin] else None
        token = pin if pin.startswith("A") else pin[1:]
        if not re.search(rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])", firmware or "") and \
           not (num and re.search(rf"(?<![A-Za-z0-9_]){num}(?![A-Za-z0-9_])", firmware or "")):
            probs.append(f"the sketch never refers to pin {pin}")
        if mode == "din_pullup" and "INPUT_PULLUP" not in (firmware or ""):
            probs.append(f"{pin} is din_pullup but the sketch never uses INPUT_PULLUP")
    return {"id": "firmware", "title": "The sketch uses the pins the wiring uses", "ok": not probs,
            "detail": "; ".join(probs) or "pins match"}


def _probe(conn, catalogue, board, net, to_v):
    """Voltage of a net when tugged through 10 Mohm toward to_v, with outputs low and nothing pressed."""
    lin, nonlin, leds, gnd, _rl = _elements(conn, catalogue, board, "low", False, 0.5, "bright")
    lin += [("V", "_probe", gnd, to_v, "probe"), ("R", "_probe", net, 1e7)]
    for states in itertools.product(*[("on", "off")] * len(nonlin)):
        sol = sim.solve(lin, nonlin, states, gnd)
        if sol and sim.consistent(nonlin, states, *sol):
            return sol[0].get(net)
    return None


def wiring_table(conn):
    def label(h):
        if h[:2] in RAILS:
            return f"{'top' if h[0] == 'T' else 'bottom'} {'+' if h[1] == '+' else '-'} rail, hole {h[2:]}"
        return f"hole {h}"
    rows = ["| Wire | Colour | From | To | Net | Purpose |", "|---|---|---|---|---|---|"]
    purpose = {n["name"]: n["purpose"] for n in conn["nets"]}
    for w in conn["wires"]:
        rows.append(f"| {w['id']} | {w['colour']} | {label(w['from'])} | {label(w['to'])} | {w['net']} | {purpose.get(w['net'], '')} |")
    place = ["| Part | What | Where |", "|---|---|---|",
             f"| {conn['board']['ref']} | {conn['board']['name']} | rows {conn['board']['rows'][0]} and {conn['board']['rows'][1]}, columns 1 to 15, USB end at column 1 |"]
    for p in conn["parts"]:
        where = ", ".join(f"{k} in {'/'.join(v)}" for k, v in p["pins"].items())
        place.append(f"| {p['ref']} | {p['name']}{' ' + str(p['value']) if p.get('value') else ''} | {where} |")
    return "# Wiring\n\n## Place the parts\n\n" + "\n".join(place) + "\n\n## Run the jumper wires\n\n" + "\n".join(rows) + "\n"


def load_board(board_id="board-nano", breadboard_id="bb-830"):
    cat = bench_parts()
    return cat[board_id], cat[breadboard_id], cat


def is_module(part):
    """A small board with a pin header (a display or sensor module), as opposed to a discrete part (an LED, a button)
    whose pins are the part. Every part found during a forge is a module."""
    return bool(part.get("fetched") or part.get("mountSource") == "fetched" or part.get("mech_source") is not None)


# ---- where everything is, in millimetres ----------------------------------------------------------------
PITCH = 2.54
ROW_AT = {"T+": 0, "T-": 1, "a": 3.5, "b": 4.5, "c": 5.5, "d": 6.5, "e": 7.5, "f": 10.5, "g": 11.5, "h": 12.5, "i": 13.5, "j": 14.5,
          "B-": 17, "B+": 18}
FRAME = ("millimetres from the breadboard's corner beside hole column 1 on the top rail: x along its length, "
         "y across it towards the bottom rail, z up from the surface it lies on")
HEADER_MM, MODULE_PCB_MM = 2.5, 1.6          # a module's plastic header spacer and board: the usual hobby module stack
NANO_USB = {"size_mm": [7.7, 3.9], "above_pcb_mm": 1.95}      # mini-B socket on top of the Nano's board, at its column-1 end


def hole_mm(hole, margin=(0.0, 0.0)):
    """A breadboard hole's centre as [x, y] in the frame above."""
    rail = hole[:2] if hole[:2] in ("T+", "T-", "B+", "B-") else None
    row, col = rail or hole[0], int(hole[2:] if rail else hole[1:])
    return [round((col - 1) * PITCH + margin[0], 2), round(ROW_AT[row] * PITCH + margin[1], 2)]


def dimension(conn, cat):
    """Add real sizes and positions to a placed design, from the catalogue and the holes each part sits in.
    Nothing is invented: a size the catalogue does not hold is left as None."""
    bb = cat.get(conn["breadboard"]["partId"]) or {}
    length, width, thick = (bb.get("mech") or {}).get("bbox") or [None, None, None]
    cols = conn["breadboard"]["columns"]
    margin = ((length - (cols - 1) * PITCH) / 2 if length else 0.0, (width - 18 * PITCH) / 2 if width else 0.0)
    conn["frame"] = FRAME
    conn["breadboard"]["size_mm"] = [length, width, thick]
    conn["breadboard"]["hole_margin_mm"] = [round(margin[0], 2), round(margin[1], 2)]
    board = cat.get(conn["board"]["partId"]) or {}
    bpts = [hole_mm(h, margin) for hs in conn["board"]["pins"].values() for h in hs]
    if bpts and board.get("dims"):
        conn["board"]["size_mm"] = [board["dims"]["l"], board["dims"]["d"], None]
        conn["board"]["at_mm"] = [round(sum(p[0] for p in bpts) / len(bpts), 2), round(sum(p[1] for p in bpts) / len(bpts), 2), thick]
    conn["features"] = []
    if bpts and board.get("dims"):
        # the board's USB socket: at its column-1 end, on top of the board, which stands on its header over the breadboard
        conn["features"].append({"ref": conn["board"]["ref"], "what": "USB socket", "kind": "usb",
                                 "center_mm": [round(min(q[0] for q in bpts) - (board["dims"]["l"] - (max(q[0] for q in bpts) - min(q[0] for q in bpts))) / 2, 2),
                                               conn["board"]["at_mm"][1], round((thick or 0) + HEADER_MM + MODULE_PCB_MM + NANO_USB["above_pcb_mm"], 2)],
                                 "size_mm": NANO_USB["size_mm"], "axes": ["+y", "+z"], "faces": "-x", "source": "catalogue"})
    for p in conn["parts"]:
        c = cat.get(p["partId"]) or {}
        pts = [hole_mm(h, margin) for hs in p["pins"].values() for h in hs]
        p["at_mm"] = [round(sum(q[0] for q in pts) / len(pts), 2), round(sum(q[1] for q in pts) / len(pts), 2), thick]
        foot, box = c.get("footprint_mm"), (c.get("mech") or {}).get("bbox")
        if foot or box:
            p["size_mm"] = [(foot or box)[0], (foot or box)[1], box[2] if box else None]
        if c.get("model"):                    # drawn from its fitted model; the taller of model and datasheet is the room it needs
            p["model"] = {"url": f"/parts/{p['partId']}/model.stl", "height_mm": c["model"]["height_mm"], "source": c["model"].get("source")}
            if p.get("size_mm"):
                p["size_mm"][2] = max(p["size_mm"][2] or 0, c["model"]["height_mm"])
        p["on_cable"] = bool(c.get("adapter") or c.get("on_leads"))
        if c.get("adapter"):
            p["cable"] = c["adapter"].get("name")
        elif c.get("on_leads"):              # a battery pack or holder: its leads plug in, the body gives it a bay
            p["cable"] = "its own leads"
        if (c.get("interface") or {}).get("kind"):
            p["meets_a_person"] = c["interface"]["kind"]
        # a module lies flat on its header, its board reaching away from the centre of the breadboard, towards the
        # edge of the half its pins are in; pin 1 is the first pin in the part's record
        if p.get("half") in ("top", "bottom") and not p["on_cable"] and p.get("size_mm") and is_module(c):
            first = next(iter(p["pins"].values()))[0]
            p["pin1_mm"] = hole_mm(first, margin)
            p["extends"] = "-y" if p["half"] == "top" else "+y"
            along, across = (-1 if p.get("flipped") else 1), (-1 if p["extends"] == "-y" else 1)
            L, Wd = p["size_mm"][0], p["size_mm"][1]
            top = round((thick or 0) + HEADER_MM + MODULE_PCB_MM, 2)
            # the module's own outline over the board, so nothing else is modelled into its space
            ends = [p["pin1_mm"][0] - along * 1.27, p["pin1_mm"][0] + along * (L - 1.27)]
            sides = [p["pin1_mm"][1] - across * 1.27, p["pin1_mm"][1] + across * (Wd - 1.27)]
            p["outline_mm"] = {"min": [round(min(ends), 2), round(min(sides), 2), thick], "max": [round(max(ends), 2), round(max(sides), 2), top]}
            ft = c.get("feature")
            if ft and p.get("meets_a_person"):
                conn["features"].append({"ref": p["ref"], "what": ft["what"], "kind": p["meets_a_person"],
                                         "center_mm": [round(p["pin1_mm"][0] + along * ft["offset_mm"][0], 2),
                                                       round(p["pin1_mm"][1] + across * ft["offset_mm"][1], 2), top],
                                         "size_mm": ft["size_mm"], "axes": ["+x", "+y"], "faces": "+z", "source": ft["source"]})
        # a discrete part (an LED, a button, a knob, a light sensor) is what a person meets: its pins place it
        if p.get("meets_a_person") and not is_module(c) and not p["on_cable"] and (c.get("mech") or {}).get("bbox"):
            bx = c["mech"]["bbox"]
            conn["features"].append({"ref": p["ref"], "what": {"press": "button cap", "knob": "knob", "light": "light",
                                                               "sense_light": "light sensor", "sound": "buzzer"}.get(p["meets_a_person"], "part"),
                                     "kind": p["meets_a_person"], "center_mm": [p["at_mm"][0], p["at_mm"][1], round((thick or 0) + bx[2], 2)],
                                     "size_mm": [bx[0], bx[1]], "axes": ["+x", "+y"], "faces": "+z", "source": "pin geometry"})
        if p.get("meets_a_person") and not p["on_cable"] and not any(f["ref"] == p["ref"] for f in conn["features"]):
            p["position_unknown"] = True
        src = (c.get("sources") or [{}])[0]
        p["source"] = {"vendor": src.get("vendor") or c.get("vendor"), "url": src.get("url"), "price": c.get("unitCost1"),
                       "datasheet": (c.get("datasheet") or {}).get("url"), "held": bool(c.get("verified"))}
    return conn


def collisions(conn, cat):
    """Pairs of bodies that share space on the breadboard, judged from the holes each part's pins are in and its
    real size. -> (problems, sizes_unknown). The dev board's own body counts."""
    n = max((int(h[1:]) for hs in conn["board"]["pins"].values() for h in hs), default=0)
    rects, unknown = [("the dev board", board_rect(n))], []
    for p in conn["parts"]:
        c = cat.get(p["partId"]) or {}
        cols_ = [int(h[1:]) for hs in p["pins"].values() for h in hs if h[:2] not in RAILS]
        r = body_rect(c, p.get("half"), cols_, bool(p.get("flipped"))) if cols_ else None
        if r:
            rects.append((p["ref"], r))
        elif not c.get("adapter"):
            unknown.append(p["ref"])
    bad = []
    for i, (a, ra) in enumerate(rects):
        for b, rb in rects[i + 1:]:
            if _touch(ra, rb):
                over = (min(ra[2], rb[2]) - max(ra[0], rb[0]), min(ra[3], rb[3]) - max(ra[1], rb[1]))
                bad.append(f"{a} and {b} share {over[0]:.1f} x {over[1]:.1f} mm of the breadboard")
    return bad, unknown


AXIS = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def to_product(conn, seat):
    """A function taking a point and a direction in the breadboard's frame (see FRAME) to the product's frame, through
    the seat Archie states. The breadboard's +x points away from its USB end, its top faces `top_faces`; looking at its
    top with the USB end on your left, the row-a edge is the upper one. None if the seat is not usable."""
    ex = tuple(-v for v in AXIS.get(seat.get("usb_end"), (0, 0, 0)))
    ey = AXIS.get(seat.get("top_faces"))
    if not ey or not any(ex) or any(a and b for a, b in zip(ex, ey)):
        return None
    ez = _cross(ex, ey)
    L, Wd, T = conn["breadboard"]["size_mm"]
    c0 = (L / 2, T / 2, Wd / 2)
    cb = [(a + b) / 2 for a, b in zip(seat["min_mm"], seat["max_mm"])]

    def point(p):                                   # p = [x, y, z] in the breadboard frame
        v = (p[0] - c0[0], p[2] - c0[1], p[1] - c0[2])   # as (along, up, across)
        return [round(cb[i] + ex[i] * v[0] + ey[i] * v[1] + ez[i] * v[2], 2) for i in range(3)]

    def direction(name):                            # "+x" ... "-z" in the breadboard frame
        d = AXIS[name]
        v = (d[0], d[2], d[1])
        out = tuple(ex[i] * v[0] + ey[i] * v[1] + ez[i] * v[2] for i in range(3))
        return next(k for k, a in AXIS.items() if a == out)

    return point, direction
