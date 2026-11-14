"""Draw visible wires for the nets the agent connected by label. Deterministic, and proven safe:
the netlist must be identical before and after, and ERC must stay clean, or the file is rolled back."""
import re

GRID = 2.54


def parse_netlist(text):
    """'  NET: R1/1, R2/2' lines -> {net: [(ref, pin), ...]}"""
    nets, in_nets = {}, False
    for line in text.splitlines():
        if line.strip().startswith("Nets ("):
            in_nets = True
            continue
        if in_nets and ":" in line:
            name, conns = line.strip().split(":", 1)
            pins = [tuple(c.strip().split("/", 1)) for c in conns.split(",") if "/" in c]
            if pins:
                nets[name.strip()] = pins
    return nets


def connectivity(nets):
    return {frozenset(p) for p in nets.values() if len(p) > 1}


def parse_pins(text):
    """'  Pin 1 (A): x=50.8, y=76.2, angle=0°' -> {pin: (x, y)}"""
    return {m[0]: (float(m[1]), float(m[2]))
            for m in re.findall(r"Pin (\S+) \(.*?\): x=(-?[\d.]+), y=(-?[\d.]+)", text)}


def _on_segment(pt, a, b, eps=0.05):
    (x, y), (x1, y1), (x2, y2) = pt, a, b
    if abs(x1 - x2) < eps:
        return abs(x - x1) < eps and min(y1, y2) - eps <= y <= max(y1, y2) + eps
    if abs(y1 - y2) < eps:
        return abs(y - y1) < eps and min(x1, x2) - eps <= x <= max(x1, x2) + eps
    return False


def _clean(path):
    out = [path[0]]
    for pt in path[1:]:
        if abs(pt[0] - out[-1][0]) > 1e-6 or abs(pt[1] - out[-1][1]) > 1e-6:
            out.append(pt)
    return [[round(x, 2), round(y, 2)] for x, y in out]


def plan_wires(nets, locs):
    """locs: {ref: {pin: (x, y)}}. Returns (wires, skipped).
    Every net becomes a chain of pin-to-pin wires. A wire is accepted only if none of its segments
    touches a pin of another net or a corner of another net's wire, so it cannot create a short."""
    pin_net = {(r, p): name for name, pins in nets.items() for r, p in pins}
    allpins = [(x, y, ref, pin) for ref, pins in locs.items() for pin, (x, y) in pins.items()]
    centre = {ref: sum(x for x, _ in pins.values()) / len(pins) for ref, pins in locs.items()}
    floor = max(y for _, y, _, _ in allpins) + 3 * GRID
    accepted, rails, skipped = [], 0, 0          # accepted: (net, path)

    def ok(net, path):
        segs = list(zip(path, path[1:]))
        for x, y, ref, pin in allpins:
            if pin_net.get((ref, pin)) == net:
                continue
            if any(_on_segment((x, y), a, b) for a, b in segs):
                return False
        for other, opath in accepted:
            if other == net:
                continue
            osegs = list(zip(opath, opath[1:]))
            if any(_on_segment(c, a, b) for c in opath for a, b in segs):
                return False
            if any(_on_segment(c, a, b) for c in path for a, b in osegs):
                return False
        return True

    for name in sorted(nets):
        pts = sorted((locs[r][p] + (r,) for r, p in nets[name] if r in locs and p in locs[r]))
        for (ax, ay, ar), (bx, by, br) in zip(pts, pts[1:]):
            cands = []
            if ax >= centre[ar] and bx <= centre[br] and bx - ax >= GRID:          # pins face each other
                mx = round(((ax + bx) / 2) / GRID) * GRID
                cands.append([[ax, ay], [mx, ay], [mx, by], [bx, by]])
            for k in range(1, 5):                                   # C-shape beside the two pins
                for side in ((1, -1) if ax >= centre[ar] else (-1, 1)):
                    j = (max(ax, bx) if side > 0 else min(ax, bx)) + side * GRID * k
                    cands.append([[ax, ay], [j, ay], [j, by], [bx, by]])
            sides_a = [1, -1] if ax >= centre[ar] else [-1, 1]
            sides_b = [-1, 1] if bx <= centre[br] else [1, -1]
            for k in range(1, 6):
                for sa in sides_a:
                    for sb in sides_b:
                        ja, jb = ax + sa * GRID * k, bx + sb * GRID * k
                        yr = floor + rails * GRID
                        cands.append([[ax, ay], [ja, ay], [ja, yr], [jb, yr], [jb, by], [bx, by]])
            for path in cands:
                path = _clean(path)
                if len(path) >= 2 and ok(name, path):
                    accepted.append((name, path))
                    if len(path) > 4:
                        rails += 1
                    break
            else:
                skipped += 1
    return [p for _, p in accepted], skipped


async def draw_wires(tool, sch_path, parse_erc):
    """tool(name, args) -> text. Returns a short status string for the ledger."""
    before_text = await tool("generate_netlist", {"schematicPath": str(sch_path)})
    nets = parse_netlist(before_text)
    refs = sorted({r for pins in nets.values() for r, _ in pins})
    locs = {}
    for ref in refs:
        pins = parse_pins(await tool("get_schematic_pin_locations",
                                     {"schematicPath": str(sch_path), "reference": ref}))
        if pins:
            locs[ref] = pins
    if not nets or not locs:
        return "no wires drawn: netlist or pin locations unavailable"
    backup = sch_path.read_bytes()
    wires, skipped = plan_wires(nets, locs)
    for w in wires:
        await tool("add_schematic_wire", {"schematicPath": str(sch_path), "waypoints": w})
    after = parse_netlist(await tool("generate_netlist", {"schematicPath": str(sch_path)}))
    erc = parse_erc(await tool("run_erc", {"schematicPath": str(sch_path)}))
    if connectivity(after) != connectivity(nets) or erc:
        sch_path.write_bytes(backup)
        return f"wires rolled back: they changed connectivity or ERC ({len(erc)} errors); labels kept"
    return (f"{len(wires)} wires drawn; netlist identical before and after"
            + (f" ({skipped} connection(s) left as labels)" if skipped else ""))
