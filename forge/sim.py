"""Functional check: a small DC circuit solver for the catalogue's parts.
The Physics agent writes acceptance scenarios from the idea (behaviour.json); this code simulates the
committed netlist in each scenario and compares which LEDs are lit. ERC proves the schematic is legal;
this proves it does what was asked."""
import itertools
import re

import numpy as np

LED_ON_A = 0.001


def parse_value(text, default):
    """'10k', '4.7K', '100', '100R', '1M', '220 ohm' -> ohms."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*([kKmMrR]?)", str(text or ""))
    if not m:
        return default
    return float(m.group(1)) * {"k": 1e3, "K": 1e3, "M": 1e6, "m": 1e6}.get(m.group(2), 1.0)


def parse_components(netlist_text):
    head = netlist_text.split("Nets (")[0]
    return {ref: (value, fp) for ref, value, fp in re.findall(r"^\s+(\S+): (.*?) \((.*?)\)\s*$", head, re.M)}


def build(nets, comps, catalogue, scenario):
    """-> (elements, node_of, leds, unsupported). Elements are tuples understood by solve()."""
    by_fp = {p["kicadFootprint"]: p for p in catalogue.values()}
    node = {}
    for name, pins in nets.items():
        for ref, pin in pins:
            node[(ref, pin)] = name
    n = lambda ref, pin: node.setdefault((ref, pin), f"_nc_{ref}_{pin}")
    lin, nonlin, leds, unsupported, ground = [], [], [], [], None
    for ref, (value, fp) in comps.items():
        part = by_fp.get(fp)
        sim = (part or {}).get("sim")
        if not sim:
            unsupported.append(f"{ref} ({value})")
            continue
        t = sim["type"]
        if t == "vsource":
            lin.append(("V", n(ref, "1"), n(ref, "2"), sim["v"], f"{ref}"))
            ground = ground or n(ref, "2")
        elif t == "resistor":
            lin.append(("R", n(ref, "1"), n(ref, "2"), max(parse_value(value, 1e3), 0.01)))
        elif t == "ldr":
            lin.append(("R", n(ref, "1"), n(ref, "2"), sim["bright"] if scenario.get("light") == "bright" else sim["dark"]))
        elif t == "fuse":
            lin.append(("R", n(ref, "1"), n(ref, "2"), 0.05))
        elif t == "switch":
            if scenario.get("switch", "on") == "on":
                lin.append(("R", n(ref, "1"), n(ref, "2"), 0.01))
        elif t == "pot":
            k = min(max(float(scenario.get("knob", 0.5)), 0.0), 1.0)
            total = parse_value(value, 1e4)
            lin += [("R", n(ref, "1"), n(ref, "2"), k * total + 1), ("R", n(ref, "2"), n(ref, "3"), (1 - k) * total + 1)]
        elif t == "led":
            nonlin.append(("LED", ref, n(ref, "2"), n(ref, "1"), sim.get("vf", 3.0), sim.get("rd", 2.0)))     # anode pin 2, cathode pin 1
            leds.append(ref)
        elif t == "npn":
            nonlin.append(("NPN", ref, n(ref, "3"), n(ref, "2"), n(ref, "1"), sim.get("beta", 150)))   # C, B, E
        elif t == "nmos":
            nonlin.append(("NMOS", ref, n(ref, "2"), n(ref, "1"), n(ref, "3"), sim.get("vth", 2.0)))   # D, G, S
        elif t == "led_driver":          # 1 VIN+, 2 GND, 3 LED+, 4 LED-: passes VIN to LED+, sinks LED- to GND
            lin += [("R", n(ref, "1"), n(ref, "3"), 0.05), ("R", n(ref, "4"), n(ref, "2"), sim.get("sense", 0.5))]
        else:
            unsupported.append(f"{ref} ({value})")
    return lin, nonlin, leds, unsupported, ground


def solve(lin, nonlin, states, ground):
    """Modified nodal analysis for one assumed state of every nonlinear part. -> (voltages, currents) or None."""
    els = list(lin)
    extra = 0
    for (kind, ref, *a), st in zip(nonlin, states):
        if kind == "LED" and st == "on":
            mid = f"_led_{ref}"
            els += [("V", a[0], mid, a[2], f"led:{ref}"), ("R", mid, a[1], a[3] if len(a) > 3 else 2.0)]
        elif kind == "DIODE" and st == "on":
            mid = f"_dio_{ref}"
            els += [("V", a[0], mid, a[2], f"dio:{ref}"), ("R", mid, a[1], 0.05)]
        elif kind == "NPN" and st != "off":
            c, b, e, beta = a
            els.append(("V", b, e, 0.7, f"be:{ref}"))
            els.append(("F", c, e, beta, f"be:{ref}") if st == "active" else ("V", c, e, 0.2, f"ce:{ref}"))
        elif kind == "NMOS" and st == "on":
            els.append(("R", a[0], a[2], 0.05))
    nodes = sorted({x for el in els for x in el[1:3]} | {x for nl in nonlin for x in nl[2:5] if isinstance(x, str)})
    if ground not in nodes:
        return None
    idx = {nm: i for i, nm in enumerate(x for x in nodes if x != ground)}
    vs = [el for el in els if el[0] == "V"]
    vi = {el[4]: len(idx) + k for k, el in enumerate(vs)}
    N = len(idx) + len(vs)
    A, z = np.zeros((N, N)), np.zeros(N)
    for i in range(len(idx)):
        A[i, i] += 1e-9                                   # tiny leak so floating nodes are solvable
    def at(nm):
        return idx.get(nm)
    for el in els:
        if el[0] == "R":
            g, p, q = 1.0 / el[3], at(el[1]), at(el[2])
            if p is not None: A[p, p] += g
            if q is not None: A[q, q] += g
            if p is not None and q is not None:
                A[p, q] -= g; A[q, p] -= g
        elif el[0] == "V":
            k, p, q = vi[el[4]], at(el[1]), at(el[2])
            if p is not None: A[p, k] += 1; A[k, p] += 1
            if q is not None: A[q, k] -= 1; A[k, q] -= 1
            z[k] = el[3]
        elif el[0] == "F":                                # current beta*i(ctrl) flows from el[1] to el[2]
            k, p, q = vi[el[4]], at(el[1]), at(el[2])
            if p is not None: A[p, k] += el[3]
            if q is not None: A[q, k] -= el[3]
    try:
        x = np.linalg.solve(A, z)
    except np.linalg.LinAlgError:
        return None
    if not np.all(np.isfinite(x)):
        return None
    V = {nm: (0.0 if nm == ground else x[idx[nm]]) for nm in nodes}
    return V, {name: x[k] for name, k in vi.items()}


def consistent(nonlin, states, V, I):
    for (kind, ref, *a), st in zip(nonlin, states):
        if kind == "LED":
            if st == "on" and I[f"led:{ref}"] < -1e-9: return False
            if st == "off" and V[a[0]] - V[a[1]] > a[2] + 1e-6: return False
        elif kind == "DIODE":
            if st == "on" and I[f"dio:{ref}"] < -1e-9: return False
            if st == "off" and V[a[0]] - V[a[1]] > a[2] + 1e-6: return False
        elif kind == "NPN":
            c, b, e, beta = a
            if st == "off":
                if V[b] - V[e] > 0.7 + 1e-6: return False
            else:
                ib = I[f"be:{ref}"]
                if ib < -1e-9: return False
                if st == "active" and V[c] - V[e] < 0.2 - 1e-6: return False
                if st == "sat" and not (-1e-9 <= I[f"ce:{ref}"] <= beta * ib + 1e-9): return False
        elif kind == "NMOS":
            d, g, s, vth = a
            if (V[g] - V[s] > vth) != (st == "on"): return False
    return True


def led_currents(nets, comps, catalogue, scenario):
    """-> ({led_ref: amps}, unsupported parts, error text)."""
    lin, nonlin, leds, unsupported, ground = build(nets, comps, catalogue, scenario)
    if "GND" in {x for el in lin for x in el[1:3]}:
        ground = "GND"
    for g in list({x for el in lin for x in el[1:3]}):
        if g.strip("/").upper() in ("GND", "0V", "VSS"):
            ground = g
    if ground is None:
        return {}, unsupported, "no power source in the circuit"
    options = [{"LED": ("on", "off"), "DIODE": ("on", "off"), "NPN": ("off", "sat", "active"), "NMOS": ("on", "off")}[nl[0]] for nl in nonlin]
    for states in itertools.product(*options):
        sol = solve(lin, nonlin, states, ground)
        if sol and consistent(nonlin, states, *sol):
            return {ref: (max(sol[1].get(f"led:{ref}", 0.0), 0.0)) for ref in leds}, unsupported, None
    return {r: 0.0 for r in leds}, unsupported, "the solver found no consistent operating point"


def run_scenarios(nets, comps, catalogue, scenarios):
    """-> (problems, results)"""
    problems, results = [], []
    for sc in scenarios:
        cur, unsupported, err = led_currents(nets, comps, catalogue, sc)
        lit = any(i > LED_ON_A for i in cur.values())
        want = sc.get("expect_led") == "on"
        cond = ", ".join(f"{k} {sc[k]}" for k in ("switch", "light", "knob") if sc.get(k) is not None) or "powered"
        results.append({"scenario": sc.get("name"), "conditions": cond, "expected": sc.get("expect_led"),
                        "simulated": "on" if lit else "off", "led_mA": {k: round(v * 1000, 2) for k, v in cur.items()}})
        if unsupported:
            problems.append("cannot simulate: " + ", ".join(unsupported[:4]))
            break
        if err:
            problems.append(f"scenario '{sc.get('name')}' ({cond}): {err}")
        elif lit != want:
            ma = ", ".join(f"{k} {v*1000:.2f} mA" for k, v in cur.items()) or "no LED in the circuit"
            problems.append(f"scenario '{sc.get('name')}' ({cond}): LED expected {sc.get('expect_led')}, simulated "
                            f"{'on' if lit else 'off'} ({ma})")
    return problems, results
