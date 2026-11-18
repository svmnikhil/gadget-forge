"""Gates are code. The model never grades itself. Each returns (passed, output, input_paths)."""
import json
import re
import subprocess
import sys
from pathlib import Path

from .plan import load_catalogue, load_method


def _thresholds(gate_id):
    from .plan import gate_defs
    return gate_defs()[gate_id]["thresholds"]


def gate_physics(design_dir):
    """calcs.py must print JSON {led_current_a, power_w, runtime_h, junction_temp_c};
    assumptions.md must state the same numbers (parity)."""
    t = _thresholds("physics_calcs")
    d = Path(design_dir) / "phase-3"
    calcs, assumptions = d / "calcs.py", d / "assumptions.md"
    paths = [calcs, assumptions]
    if not calcs.exists() or not assumptions.exists():
        return False, "missing calcs.py or assumptions.md", paths
    run = subprocess.run([sys.executable, "-I", str(calcs)], capture_output=True, text=True, timeout=30)
    if run.returncode != 0:
        return False, f"calcs.py failed: {run.stderr[-400:]}", paths
    try:
        r = json.loads(run.stdout.strip().splitlines()[-1])
    except Exception:
        return False, "calcs.py did not print a JSON result on its last line", paths
    problems = []
    mains = r.get("runtime_h") is None            # wall-powered: no battery, so no runtime to check
    for k in ("led_current_a", "power_w", "junction_temp_c") + (() if mains else ("runtime_h",)):
        if not isinstance(r.get(k), (int, float)) or isinstance(r.get(k), bool) or r[k] != r[k] or abs(r[k]) == float("inf"):
            problems.append(f"missing {k}")
    if not problems:
        if not mains and r["runtime_h"] < t["min_runtime_h"]:
            problems.append(f"runtime {r['runtime_h']:.2f}h < {t['min_runtime_h']}h")
        if r["junction_temp_c"] > t["max_junction_c"]:
            problems.append(f"junction {r['junction_temp_c']:.0f}C > {t['max_junction_c']}C")
        stated = [float(x) for x in re.findall(r"-?\d+\.?\d*", assumptions.read_text())]
        for k in ("led_current_a",) + (() if mains else ("runtime_h",)):
            scales = (1, 1000) if k == "led_current_a" else (1, 60)      # A or mA; hours or minutes
            if not any(abs(s - r[k] * m) <= t["parity_tol"] * abs(r[k] * m) for s in stated for m in scales):
                problems.append(f"assumptions.md does not state {k}={r[k]:.2f} (parity)")
    beh = d / "behaviour.json"
    paths.append(beh)
    try:
        sc = json.loads(beh.read_text())
        if len(sc) < 2 or not {"on", "off"} <= {x.get("expect_led") for x in sc}:
            problems.append("behaviour.json needs at least one scenario expecting the LED on and one expecting it off")
        for x in sc:
            if x.get("switch") not in (None, "on", "off") or x.get("light") not in (None, "dark", "bright"):
                problems.append(f"behaviour scenario '{x.get('name')}' uses an unknown condition")
    except Exception:
        problems.append("behaviour.json missing or not valid JSON")
    return (not problems), ("; ".join(problems) or f"ok {json.dumps(r)}"), paths


def gate_electrical(design_dir, rules):
    """rules = {'errors': [...]} read back from KiCad (ERC, plus DRC if a board exists) by the
    runner itself after the agent's tool calls. A tool call is only *sent*; this is the proof."""
    t = _thresholds("electrical_drc")
    d = Path(design_dir) / "phase-5"
    cat = load_catalogue()
    problems = []
    errors = rules.get("errors", ["rule check was not run"]) if rules else ["rule check was not run"]
    if len(errors) > t["max_rule_errors"]:
        problems.append(f"{len(errors)} rule errors: " + "; ".join(map(str, errors[:5])))
    if not list(d.glob("*.kicad_sch")):
        problems.append("no schematic on disk")
    if not list(d.glob("**/*.pdf")):
        problems.append("schematic PDF export missing")
    bom_file = d / "bom.json"
    if not bom_file.exists():
        problems.append("bom.json missing")
    else:
        cost = 0.0
        try:
            lines = json.loads(bom_file.read_text())
        except Exception:
            lines, _ = [], problems.append("bom.json is not valid JSON")
        for line in lines:
            part = cat.get(line.get("partId"))
            if part is None:
                problems.append(f"{line.get('partId')} is not a catalogue part")
            elif not part["v1Allowed"]:
                problems.append(f"{line['partId']} violates the V1 rule")
            else:
                cost += part["unitCost1"] * line.get("qty", 1)
        if not lines:
            problems.append("BOM is empty")
        if cost > t["max_cost_qty1"]:
            problems.append(f"BOM cost {cost:.2f} > {t['max_cost_qty1']}")
    # Functional check: simulate the committed netlist against the acceptance scenarios from Physics.
    sim_note = ""
    beh, netfile = Path(design_dir) / "phase-3" / "behaviour.json", d / "netlist.txt"
    if beh.exists() and netfile.exists():
        from . import sim
        from .kicad_netlist import parse_netlist
        text = netfile.read_text()
        try:
            sim_problems, results = sim.run_scenarios(parse_netlist(text), sim.parse_components(text), cat,
                                                      json.loads(beh.read_text()))
        except Exception as e:
            sim_problems, results = [f"simulation crashed: {type(e).__name__}: {e}"], []
        (d / "sim.json").write_text(json.dumps(results, indent=1, default=float))
        problems += sim_problems
        sim_note = f", {len(results)}/{len(results)} behaviours simulated correctly"
    elif beh.exists():
        problems.append("no netlist to simulate")
    paths = [p for p in d.rglob("*") if p.is_file() and p.suffix in (".kicad_sch", ".kicad_pcb", ".json")]
    if problems and rules and rules.get("notes"):
        problems.append("diagnostics: " + " ; ".join(rules["notes"]))
    return (not problems), ("; ".join(problems) or f"ok: rule check clean{sim_note}, BOM within V1"), paths


def gate_mechanical(design_dir):
    """Enclosure parameters must fit the verified BOM; the STL on disk must be a closed solid that
    matches those parameters."""
    from . import mech
    t = _thresholds("mechanical_fit")
    d = Path(design_dir) / "phase-6"
    pfile, stl = d / "enclosure.json", d / "enclosure.stl"
    paths = [pfile, stl]
    if not pfile.exists() or not stl.exists():
        return False, "missing enclosure.json or enclosure.stl", paths
    p = json.loads(pfile.read_text())
    bom_file = Path(design_dir) / "phase-5" / "bom.json"
    bom = json.loads(bom_file.read_text()) if bom_file.exists() else []
    if "main" in p:                                        # general form: main body + features
        try:
            problems, size, nparts = mech.check_general(p, bom, load_catalogue(), t)
            expect = sum(len(ts) for _, ts in mech.solids(p))
        except Exception as e:
            return False, f"enclosure.json is not a valid design: {type(e).__name__}: {e}", paths
        tris = mech.read_stl(stl)
        if len(tris) != expect:
            problems.append("STL does not match enclosure.json")
        ok = (f"ok: {p['main']['kind']} body + {len(p.get('features', []))} features, holds {nparts} parts, "
              f"wall {p['main']['wall_mm']} mm, {size[0]} x {size[1]} x {size[2]} mm, all solids closed")
        return (not problems), ("; ".join(problems) or ok), paths
    need = mech.requirements(bom, load_catalogue())
    problems, total = mech.check(p, need, t)
    tris = mech.read_stl(stl)
    if not mech.watertight(tris):
        problems.append("STL is not a closed solid")
    if len(tris) != len(mech.triangles(p)):
        problems.append("STL does not match enclosure.json")
    ok = (f"ok: holds {len(need['parts'])} parts, wall {p['wall_mm']} mm, {total} mm long, "
          f"closed solid ({len(tris)} triangles)")
    return (not problems), ("; ".join(problems) or ok), paths


def gate_electrical_bench(design_dir):
    """Benchtop V1: the committed breadboard wiring must implement the committed design, and the design must
    survive an engineer's pre-power checks. Reads only files on disk; writes checks.json as evidence."""
    from . import bench
    t = _thresholds("electrical_bench")
    d = Path(design_dir) / "phase-5"
    files = [d / "design.json", d / "connections.json", d / "firmware" / "firmware.ino", d / "bom.json"]
    if not files[0].exists():
        return False, "missing design.json", files
    design = json.loads(files[0].read_text())
    conn = json.loads(files[1].read_text()) if files[1].exists() else None
    firmware = files[2].read_text() if files[2].exists() else ""
    # the goal spec's lumen requirement, if it states one, becomes a threshold here
    specfile = Path(design_dir) / "phase-1" / "goalspec.json"
    if specfile.exists():
        import re as _re
        spec = json.loads(specfile.read_text())
        lms = [float(m.group(1)) for r in spec.get("functional", []) + spec.get("constraints", [])
               for m in [_re.search(r"(\d+(?:\.\d+)?)\s*(?:lm\b|lumen)", r.get("text", ""), _re.I)] if m]
        if lms:
            t = dict(t, min_lumens=max(lms))
    try:
        board, breadboard, cat = bench.load_board(design.get("boardId", "board-nano"), design.get("breadboardId", "bb-830"))
        checks, facts = bench.check(design, conn, firmware, board, breadboard, cat, t)
    except Exception as e:
        return False, f"design.json is not a valid bench design: {type(e).__name__}: {e}", files
    if not files[3].exists():
        checks.append({"id": "bom", "title": "A parts list exists", "ok": False, "detail": "missing bom.json"})

    # firmware: compile it and run the acceptance scenarios on a simulated ATmega328P (step F).
    # Missing tools are recorded honestly instead of failing the design.
    not_checked = []
    fw_note = ""
    wiring_ok = not [c for c in checks if not c["ok"]]
    if wiring_ok:
        from . import firmware as fwmod
        behfile = Path(design_dir) / "phase-3" / "behaviour.json"
        behaviour = json.loads(behfile.read_text()) if behfile.exists() else []
        btn = next((p["pin"] for p in design.get("pin_modes", []) if p["mode"] == "din_pullup"), None)
        led = next((p["pin"] for p in design.get("pin_modes", []) if p["mode"] in ("dout", "pwm")), None)
        if fwmod.compile_hint():
            not_checked.append(f"firmware not compiled: {fwmod.compile_hint()}")
            fw_note = "Firmware not compiled or run yet (toolchain not installed)"
        else:
            hexf, log = fwmod.compile_sketch(firmware)
            if hexf is None:
                checks.append({"id": "fw_compile", "title": "The sketch compiles for the board", "ok": False,
                               "detail": log[-600:]})
            else:
                checks.append({"id": "fw_compile", "title": "The sketch compiles for the board", "ok": True, "detail": log[:200]})
                if not behaviour or not btn or not led:
                    not_checked.append("behaviour not simulated: no scenarios or no button/LED pin to drive")
                    fw_note = "Firmware compiles; behaviour not simulated"
                elif fwmod.sim_hint():
                    not_checked.append(f"behaviour not simulated: {fwmod.sim_hint()}")
                    fw_note = "Firmware compiles; simulator not installed"
                else:
                    res, slog = fwmod.simulate(hexf, behaviour, btn, led)
                    if res is None:
                        checks.append({"id": "fw_behaviour", "title": "The firmware passes every acceptance scenario on a simulated MCU",
                                       "ok": False, "detail": f"simulator error: {slog[-400:]}"})
                    else:
                        fails = [f"{x['name']}: expected {x['expect']}, got {x['got']}" for x in res["scenarios"] if not x["ok"]]
                        if not res.get("hold_ok", True):
                            fails.append("held press: must toggle exactly once (debounce, no flicker)")
                        detail = (", ".join(fails) + " - the simulated button bounces for 4 ms like a real one; debounce properly") if fails else                                  f"{len(res['scenarios'])} scenarios and the held-press test pass (with 4 ms contact bounce injected)"
                        checks.append({"id": "fw_behaviour", "title": "The firmware passes every acceptance scenario on a simulated MCU",
                                       "ok": not fails, "detail": detail})
                        if res.get("not_simulated"):
                            not_checked.append(f"scenarios not simulated (sensor/knob stimulus not modelled yet): {', '.join(res['not_simulated'])}")
                        fw_note = "Firmware compiled and simulated" if not fails else ""

    (d / "checks.json").write_text(json.dumps({"checks": checks, "facts": facts,
                                               "not_checked": not_checked or ["firmware is not compiled yet"]}, indent=1))
    bad = [c for c in checks if not c["ok"]]
    if bad:
        return False, "; ".join(f"{c['title']}: {c['detail']}" for c in bad)[:900], files + [d / "checks.json"]
    ok = (f"ok: {len(checks)} checks passed on the {board['name']}; {len(conn['wires'])} jumper wires, "
          f"{len(conn['parts'])} parts; worst pin {facts.get('worst_pin_mA', 0)} mA, 5 V rail {facts.get('rail5_mA', 0)} mA. "
          f"{fw_note or 'Firmware not compiled or run yet'}")
    return True, ok, files + [d / "checks.json"]


def gate_mechanical_bench(design_dir):
    """The hinged cover: rebuild it from cover.json and hold it to the engineering checks."""
    from . import cover
    from .tray import bench_parts, printers
    t = _thresholds("mechanical_bench")
    d = Path(design_dir) / "phase-6"
    files = [d / "cover.json", d / "cover.stl", d / "print.md"]
    conn_file = Path(design_dir) / "phase-5" / "connections.json"
    if not files[0].exists() or not conn_file.exists():
        return False, "missing cover.json or the electrical connections it covers", files
    meta = json.loads(files[0].read_text())
    conn = json.loads(conn_file.read_text())
    cat = bench_parts()
    printer = printers().get(meta.get("printerId")) or printers()["generic-220"]
    try:
        rebuilt = {k: v for k, v in meta.items() if k not in ("size_mm", "cover_knuckles_x", "volume_cm3")}
        spec, tray_solid = cover.tray_context(conn, cat, printer)
        solid = cover.build(rebuilt, spec, conn)
        checks = cover.check(rebuilt, solid, spec, tray_solid, conn, cat, printer, t)
    except Exception as e:
        return False, f"cover.json does not rebuild: {type(e).__name__}: {e}"[:600], files
    if not files[1].exists() or files[1].stat().st_size < 1000:
        checks.append({"id": "stl", "title": "The printable file exists", "ok": False, "detail": "cover.stl is missing or empty"})
    elif abs(solid.volume / 1000 - meta.get("volume_cm3", -1)) > max(0.5, solid.volume / 100000):
        checks.append({"id": "stl", "title": "The printable file matches the design", "ok": False,
                       "detail": f"rebuilt volume {solid.volume / 1000:.1f} cm3 differs from the recorded {meta.get('volume_cm3')} cm3"})
    bad = [c for c in checks if not c["ok"]]
    if bad:
        return False, "; ".join(f"{c['title']}: {c['detail']}" for c in bad)[:900], files
    s = rebuilt["size_mm"]
    ok = (f"ok: cover {s[0]} x {s[1]} x {s[2]} mm on {rebuilt['trayPieceId']} (route: {meta.get('route')}), "
          f"{checks[1]['detail']}, hinge and bed checks clean. Not load-tested; fit needs a real print")
    return True, ok, files


def gate_goal_spec(design_dir):
    """The goal spec is the ideal every later gate is judged against; code checks it is testable."""
    t = _thresholds("goal_spec")
    d = Path(design_dir) / "phase-1"
    files = [d / "goalspec.json", Path(design_dir) / "phase-3" / "behaviour.json"]
    if not files[0].exists():
        return False, "missing goalspec.json", files
    spec = json.loads(files[0].read_text())
    problems = []
    if not spec.get("intent", "").strip():
        problems.append("intent is empty")
    ids = [x["id"] for k in ("functional", "constraints", "interfaces") for x in spec.get(k, [])]
    if len(set(ids)) != len(ids):
        problems.append("requirement ids are not unique")
    if not spec.get("functional"):
        problems.append("no functional requirements")
    acc = spec.get("acceptance", [])
    if len(acc) < t["min_acceptance"]:
        problems.append(f"fewer than {t['min_acceptance']} acceptance scenarios")
    states = {a.get("expect_led") for a in acc}
    if not {"on", "off"} <= states:
        problems.append("acceptance must include at least one state where the light is on and one where it is off")
    kinds = {"press", "light", "knob", "sense_light", "sound", "usb"}
    for i in spec.get("interfaces", []):
        if i.get("kind") not in kinds:
            problems.append(f"interface {i.get('id')}: unknown kind '{i.get('kind')}' (one of {sorted(kinds)})")
    # an illumination device must say how much light, or admit it is only an indicator.
    # promoted from a shadow-review finding: a spec without this line lets a 13 mA indicator pass as a "desk light".
    import re as _re
    intent_all = spec.get("intent", "") + " " + spec.get("use_context", "")
    if _re.search(r"\b(light|lamp|torch|flashlight|lantern)\b", spec.get("intent", ""), _re.I) \
            and "indicator" not in intent_all.lower():
        texts = [r.get("text", "") for r in spec.get("functional", []) + spec.get("constraints", [])]
        if not any(_re.search(r"\d+(?:\.\d+)?\s*(?:lm\b|lumen)", t, _re.I) for t in texts):
            problems.append("the intent is an illumination device but no requirement quantifies its light output in "
                            "lumens (e.g. 'produces at least 150 lm'); add one, or call it an indicator in the intent")
    if problems:
        return False, "; ".join(problems)[:900], files
    ok = (f"ok: {len(spec.get('functional', []))} requirements, {len(spec.get('constraints', []))} constraints, "
          f"{len(spec.get('interfaces', []))} user-facing interfaces, {len(acc)} acceptance scenarios")
    return True, ok, files
