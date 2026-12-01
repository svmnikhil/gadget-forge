"""The electrical gates. Gates are code. The model never grades itself. Each returns (passed, output, input_paths)."""
import json
from pathlib import Path

from .gates_common import _thresholds, advice, settle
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


def parts_budget(spec):
    """The parts budget a goal spec states, in dollars, or None. Read from a constraint or requirement that speaks
    of cost, price or budget and carries an amount: 'parts cost under $45', 'a budget of 40 dollars'."""
    import re
    found = []
    for r in spec.get("constraints", []) + spec.get("functional", []):
        text = r.get("text", "")
        if not re.search(r"\b(cost|costs|budget|price|priced|spend)\b", text, re.I):
            continue
        for m in re.finditer(r"\$\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:dollars|bucks|CAD|USD)\b", text, re.I):
            found.append(float(m.group(1) or m.group(2)))
    return max(found) if found else None


def gate_electrical_bench(design_dir):
    """Benchtop V1: the committed breadboard wiring must implement the committed design, and the design must
    survive an engineer's pre-power checks. Reads only files on disk; writes checks.json as evidence."""
    from . import bench
    t = _thresholds("electrical_bench")
    d = Path(design_dir) / "phase-5"
    files = [d / "design.json", d / "connections.json", d / "bom.json"]
    if not files[0].exists():
        return False, "missing design.json", files
    design = json.loads(files[0].read_text())
    conn = json.loads(files[1].read_text()) if files[1].exists() else None
    # the goal spec's lumen requirement, if it states one, becomes a threshold here
    specfile = Path(design_dir) / "phase-1" / "goalspec.json"
    if specfile.exists():
        import re as _re
        spec = json.loads(specfile.read_text())
        lms = [float(m.group(1)) for r in spec.get("functional", []) + spec.get("constraints", [])
               for m in [_re.search(r"(\d+(?:\.\d+)?)\s*(?:lm\b|lumen)", r.get("text", ""), _re.I)] if m]
        if lms:
            t = dict(t, min_lumens=max(lms))
        budget = parts_budget(spec)
        if budget:                                  # the customer's stated budget replaces the default limit
            t = dict(t, max_parts_cost=budget, budget_from="the goal spec")
    try:
        board, breadboard, cat = bench.load_board(design.get("boardId", "board-nano"), design.get("breadboardId", "bb-830"))
        checks, facts = bench.check(design, conn, None, board, breadboard, cat, t)
    except Exception as e:
        return False, f"design.json is not a valid bench design: {type(e).__name__}: {e}", files
    if not files[2].exists():
        checks.append({"id": "bom", "title": "A parts list exists", "ok": False, "detail": "missing bom.json"})

    if conn:                                        # no two bodies share space on the breadboard, at their real sizes
        hit, unknown = bench.collisions(conn, cat)
        checks.append({"id": "collisions", "title": "No two parts share space on the breadboard", "ok": not hit,
                       "detail": "; ".join(hit) or f"{len(conn['parts'])} part(s) clear of each other and of the board"
                                 + (f"; size not known for {', '.join(unknown)}" if unknown else "")})

    # every sensor a scenario names must be read by exactly one ADC pin
    behfile = Path(design_dir) / "phase-3" / "behaviour.json"
    behaviour = json.loads(behfile.read_text()) if behfile.exists() else []
    named = sorted({k for sc in behaviour for k in (sc.get("sense") or {})}
                   | {k for sc in behaviour for k in ("knob", "light") if sc.get(k) is not None})    # a knob or the room's light is read too
    pressed = sorted({k for sc in behaviour for k in (sc.get("press") or {})})
    reads, buttons, sounds = {}, {}, []
    for m in design.get("pin_modes", []):
        if m.get("reads") == "sound":
            sounds.append(m)
        elif m.get("reads") and m["mode"] == "din_pullup":
            buttons.setdefault(m["reads"], []).append(m)
        elif m.get("reads"):
            reads.setdefault(m["reads"], []).append(m)
    if pressed or buttons or any(sc.get("expect_sound") for sc in behaviour):
        bp = [f"no din_pullup pin is the button '{n}': give its pin reads='{n}'" for n in pressed if n not in buttons]
        bp += [f"'{n}' names {len(ms)} buttons" for n, ms in buttons.items() if len(ms) > 1]
        bp += [f"{ms[0]['pin']} is the button '{n}', which no scenario presses" for n, ms in buttons.items() if n not in pressed]
        if any(sc.get("expect_sound") for sc in behaviour):
            if len(sounds) != 1:
                bp.append("a scenario expects a sound: exactly one output pin (dout or pwm) must have reads='sound'")
            elif sounds[0]["mode"] not in ("dout", "pwm"):
                bp.append(f"{sounds[0]['pin']} drives the sound but is not an output (dout or pwm)")
        checks.append({"id": "button_pins", "title": "Every button a scenario presses, and the sound, is on its own pin",
                       "ok": not bp, "detail": "; ".join(bp) or f"{len(pressed)} button(s)" + (", 1 sound pin" if sounds else "")})
    if named or reads:
        sp = [f"no adc pin reads '{n}': give the pin wired to that sensor reads='{n}'" for n in named if n not in reads]
        sp += [f"'{n}' is read by {len(ms)} pins" for n, ms in reads.items() if len(ms) > 1]
        sp += [f"{ms[0]['pin']} reads '{n}' but is not in adc mode" for n, ms in reads.items() if ms[0]["mode"] != "adc"]
        sp += [f"{ms[0]['pin']} reads '{n}', which no scenario names" for n, ms in reads.items() if n not in named]
        for n, ms in reads.items():
            v0, v1 = ms[0].get("volts_at_0"), ms[0].get("volts_at_1")
            if v0 is None or v1 is None:
                sp.append(f"{ms[0]['pin']} reads '{n}' but does not say what voltage the sensor gives (volts_at_0, volts_at_1)")
            elif not (0 <= v0 <= board["logic_v"] and 0 <= v1 <= board["logic_v"]):
                sp.append(f"{ms[0]['pin']} reads '{n}' at {v0} to {v1} V, outside the board's 0 to {board['logic_v']} V")
            elif abs(v0 - v1) < 0.3:
                sp.append(f"{ms[0]['pin']} reads '{n}' over only {abs(v0 - v1):.2f} V; the board cannot tell the readings apart")
        checks.append({"id": "sense_pins", "title": "Every sensor a scenario names is read by one analogue pin",
                       "ok": not sp, "detail": "; ".join(sp) or f"{len(named)} sensor reading(s) mapped to pins"})

    from . import choices
    power = choices.setting(design_dir, "power")
    if power:
        cells = [p["partId"] for p in design.get("parts", []) if (cat.get(p["partId"]) or {}).get("category") == "power"
                 and p["partId"] != "psu-5v-2a"]
        want = {"usb": not cells, "battery": any(c.startswith("bh-") for c in cells),
                "rechargeable": any("liion" in c or "lipo" in c for c in cells)}.get(power, True)
        checks.append({"id": "power_choice", "title": "The circuit is powered the way the user chose", "ok": want,
                       "detail": f"{power}: " + (", ".join(cells) or "no battery") if want else
                                 f"the user chose {power}; the parts give {', '.join(cells) or 'no battery'}"})
    (d / "checks.json").write_text(json.dumps({"checks": checks, "facts": facts,
                                               "not_checked": []}, indent=1))
    bad = settle("electrical_bench", checks)
    (d / "checks.json").write_text(json.dumps({"checks": checks, "facts": facts, "not_checked": []}, indent=1))
    if bad:
        return False, "; ".join(f"{c['title']}: {c['detail']}" for c in bad)[:900], files + [d / "checks.json"]
    ok = (f"ok: {len(checks)} checks passed on the {board['name']}; {len(conn['wires'])} jumper wires, "
          f"{len(conn['parts'])} parts; worst pin {facts.get('worst_pin_mA', 0)} mA, 5 V rail {facts.get('rail5_mA', 0)} mA. "
          "Wiring only; the firmware has its own gate.")
    ok = (ok + advice(checks))[:1400]
    return True, ok, files + [d / "checks.json"]
