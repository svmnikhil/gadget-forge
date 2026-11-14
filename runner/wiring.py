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


def plan_wires(nets, locs):
    """locs: {ref: {pin: (x, y)}}. Returns a list of waypoint lists.
    Neighbouring pins get a direct (or one-jog) wire; anything further goes via a rail below."""
    allpins = [(x, y, ref) for ref, pins in locs.items() for (x, y) in pins.values()]
    floor = max(y for _, y, _ in allpins) + 3 * GRID
    centre = {ref: sum(x for x, _ in pins.values()) / len(pins) for ref, pins in locs.items()}
    wires, rail, jog = [], 0, {}
    for name in sorted(nets):
        pts = sorted((locs[r][p] + (r,) for r, p in nets[name] if r in locs and p in locs[r]))
        for (ax, ay, ar), (bx, by, br) in zip(pts, pts[1:]):
            between = [1 for x, y, ref in allpins if ax < x < bx and ref not in (ar, br)]
            facing = ax >= centre[ar] and bx <= centre[br]     # each pin is reached from its open side
            if facing and not between and bx - ax >= GRID:
                if ay == by:
                    wires.append([[ax, ay], [bx, by]])
                else:
                    mx = round(((ax + bx) / 2) / GRID) * GRID
                    wires.append([[ax, ay], [mx, ay], [mx, by], [bx, by]])
                continue
            yr = floor + rail * GRID
            rail += 1

            def out(x, ref, other_x):          # step sideways off the pin before dropping to the rail
                side = -1 if x < centre[ref] else 1 if x > centre[ref] else (1 if other_x > x else -1)
                jog[(ref, side)] = jog.get((ref, side), 0) + 1
                return x + side * GRID * jog[(ref, side)]
            jx_a, jx_b = out(ax, ar, bx), out(bx, br, ax)
            wires.append([[ax, ay], [jx_a, ay], [jx_a, yr], [jx_b, yr], [jx_b, by], [bx, by]])
    return wires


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
    wires = plan_wires(nets, locs)
    for w in wires:
        await tool("add_schematic_wire", {"schematicPath": str(sch_path), "waypoints": w})
    after = parse_netlist(await tool("generate_netlist", {"schematicPath": str(sch_path)}))
    erc = parse_erc(await tool("run_erc", {"schematicPath": str(sch_path)}))
    if connectivity(after) != connectivity(nets) or erc:
        sch_path.write_bytes(backup)
        return f"wires rolled back: they changed connectivity or ERC ({len(erc)} errors); labels kept"
    return f"{len(wires)} wires drawn; netlist identical before and after"
