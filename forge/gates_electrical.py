"""The electrical gates. Gates are code. The model never grades itself. Each returns (passed, output, input_paths)."""
import json
from pathlib import Path

from .gates_common import _thresholds
from .plan import load_catalogue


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
