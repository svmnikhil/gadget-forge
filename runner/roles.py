"""Role agents. Each takes ctx (prompt, gate, attempt, recall, record, design_dir).
Physics is model-only. Electrical drives KiCad over MCP and returns the DRC read-back."""
import asyncio
import time
import json
import re
import os
from pathlib import Path

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent


def _model():
    from langchain.chat_models import init_chat_model
    return init_chat_model(os.environ["MODEL"])


def _trace(ctx, role):
    """LangSmith labels: one named run per gate attempt, so attempt 1 and 2 sit side by side."""
    return {"run_name": f"{role} · {ctx['gate']['gateId']} · attempt {ctx['attempt']}",
            "tags": [role, ctx["gate"]["gateId"], f"attempt-{ctx['attempt']}",
                     "recall" if ctx["recall"] else "no-recall"],
            "metadata": {"gate": ctx["gate"]["gateId"], "attempt": ctx["attempt"],
                         "recalled_lessons": len(ctx["recall"])}}


def _role_prompt(name, ctx):
    lessons = "\n".join(f"- {t}" for t in ctx["recall"]) or "(none)"
    return (f"{(ROOT / 'roles' / f'{name}.md').read_text()}\n\nIdea: {ctx['prompt']}\n"
            f"Attempt {ctx['attempt']}. Lessons recalled from earlier failed gates:\n{lessons}\n")


class Scenario(BaseModel):
    name: str = Field(description="short name, e.g. 'switch on' or 'dark room'")
    switch: str | None = Field(None, description="'on' or 'off' if the gadget has a power switch, else null")
    light: str | None = Field(None, description="'dark' or 'bright' if it senses ambient light, else null")
    knob: float | None = Field(None, description="if it has a dimmer knob: 0.0 = turned fully down, 1.0 = fully up; else null")
    expect_led: str = Field(description="'on' or 'off': what the light must do in this situation")


class PhysicsFiles(BaseModel):
    calcs_py: str = Field(description="Standalone Python, stdlib only. Its LAST printed line must be "
                          "JSON with numeric keys led_current_a, power_w, runtime_h, junction_temp_c. "
                          "If the gadget has no battery (wall or USB powered), runtime_h must be null.")
    behaviour: list[Scenario] = Field(description="2 to 4 acceptance scenarios taken from the idea: the situations "
                                      "the gadget will be in and whether its light must be on or off in each. "
                                      "Include at least one 'on' and one 'off'. The circuit will be simulated "
                                      "against these.")
    assumptions_md: str = Field(description="Markdown stating the LED, battery and efficiency. It MUST end "
                                "with the line 'Results: led_current_a = X A, runtime_h = Y h' where X and Y "
                                "are exactly the numbers the script prints (omit runtime_h if there is no battery; work them out by hand first; the "
                                "script must use fixed constants so its output is those same numbers).")


def physics(ctx):
    out = _model().with_structured_output(PhysicsFiles).invoke(_role_prompt("Physics", ctx), _trace(ctx, "Physics"))
    d = Path(ctx["design_dir"]) / "phase-3"
    d.mkdir(parents=True, exist_ok=True)
    (d / "calcs.py").write_text(out.calcs_py)
    ctx["record"]("write", "phase-3/calcs.py")
    (d / "assumptions.md").write_text(out.assumptions_md)
    ctx["record"]("write", "phase-3/assumptions.md")
    (d / "behaviour.json").write_text(json.dumps([b.model_dump(exclude_none=True) for b in out.behaviour], indent=1))
    ctx["record"]("write", "phase-3/behaviour.json", result="; ".join(f"{b.name}: LED {b.expect_led}" for b in out.behaviour))
    return None


def kicad_server_path():
    p = os.environ.get("KICAD_MCP_PATH", "")
    if not p or p.startswith("/path/to"):
        p = str(ROOT / "vendor" / "KiCAD-MCP-Server" / "dist" / "index.js")
    if not Path(p).exists():
        raise RuntimeError(f"KiCad MCP server not found at {p}. Run: bash scripts/setup_kicad_mcp.sh")
    return p


def _text(result):
    """MCP tool results arrive as a string or a list of content blocks."""
    if isinstance(result, str):
        return result
    if isinstance(result, (list, tuple)):
        return "\n".join(_text(r) for r in result)
    if isinstance(result, dict):
        return str(result.get("text", result))
    return str(getattr(result, "text", result))


def parse_erc(text):
    """Errors only; warnings are logged by KiCad but do not fail the gate."""
    errs = [ln.strip() for ln in text.splitlines() if "[error]" in ln.lower()]
    if errs:
        return errs
    for ln in text.splitlines():
        if "Errors:" in ln:
            n = int(ln.split("Errors:")[1].split()[0])
            return [f"{n} ERC error(s) (details truncated)"] if n else []
    if text.strip().startswith("ERC result: 0"):
        return []
    return [f"ERC did not run cleanly: {text[:300]}"]


def electrical(ctx):
    return asyncio.run(_electrical(ctx))


async def _electrical(ctx):
    from langchain_mcp_adapters.client import MultiServerMCPClient
    from langchain_mcp_adapters.tools import load_mcp_tools
    from langgraph.prebuilt import create_react_agent

    from forge.plan import gate_defs, load_catalogue, load_method

    gate = gate_defs()["electrical_drc"]
    env = {**os.environ}
    kpy = "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3"
    if "KICAD_PYTHON" not in env and Path(kpy).exists():     # never let the server pick the venv's Python
        env["KICAD_PYTHON"] = kpy
    env.pop("VIRTUAL_ENV", None)
    if os.environ.get("KICAD_PYTHONPATH") and not os.environ["KICAD_PYTHONPATH"].startswith("/path/to"):
        env["PYTHONPATH"] = os.environ["KICAD_PYTHONPATH"]
    client = MultiServerMCPClient({"kicad": {"command": "node", "args": [kicad_server_path()],
                                             "transport": "stdio", "env": env}})
    d = Path(ctx["design_dir"]) / "phase-5"
    d.mkdir(parents=True, exist_ok=True)
    sch = d / "design.kicad_sch"
    for stale in [sch, d / "schematic.pdf", d / "schematic.svg", d / "bom.json", d / "netlist.txt"]:
        stale.unlink(missing_ok=True)

    async with client.session("kicad") as session:          # one server process for the whole attempt
        all_tools = {t.name: t for t in await load_mcp_tools(session)}

        async def call(tool, args):                          # runner-side calls are ledgered too
            out = _text(await all_tools[tool].ainvoke(args))
            ctx["record"]("tool_call", tool if tool != "run_erc" else "run_erc (read-back)",
                          result=out[:300])
            print(f"  [kicad] {tool}: {out[:120]!r}", flush=True)
            return out

        await call("create_schematic", {"name": "design", "path": str(d)})
        tools = [t for n, t in all_tools.items() if n in gate["allowed_tools"] and n != "create_schematic"]
        parts = [{k: p[k] for k in ("partId", "name", "kicadSymbol", "kicadFootprint", "pins") if k in p}
                 for p in load_catalogue().values() if p["v1Allowed"]]
        beh_file = Path(ctx["design_dir"]) / "phase-3" / "behaviour.json"
        behaviour = beh_file.read_text() if beh_file.exists() else "[]"
        task = (_role_prompt("Electrical", ctx) +
                f"\nThe empty schematic already exists at: {sch}\n"
                f"Use ONLY these parts (symbol = kicadSymbol, footprint = kicadFootprint):\n{json.dumps(parts)}\n"
                "Build the circuit with ONE batch_add_and_connect call: every component with its "
                "reference, value, footprint, a position on a 2.54 mm grid about 25 mm apart, and a "
                "nets map {pinNumber: netName} so that EVERY pin of every component is on a named net "
                "(use list_symbol_pins first if unsure of pin numbers). Use plain net labels such as "
                "BAT+, GND, SW_OUT, LED+; do not add power symbols. Name the return net GND. Respect the "
                "pin roles listed under 'pins' for each part, and give every resistor its resistance as its "
                "value (e.g. 10k). After you finish, code will SIMULATE your circuit in each of these "
                f"situations and check whether the LED is lit:\n{behaviour}\n"
                "Work the voltages out before you wire: for a light sensor driving a transistor, the base "
                "must rise above 0.7 V only in the situation where the LED must be on. Then call run_erc and fix any "
                "[error] items. When ERC shows 0 errors, reply with ONLY a JSON list of BOM lines, "
                'e.g. [{"partId": "led-xpl-hi", "qty": 1}].')
        agent = create_react_agent(_model(), tools)
        last_ai = None
        async for update in agent.astream({"messages": [("user", task)]},
                                          {"recursion_limit": 40, **_trace(ctx, "Electrical")},
                                          stream_mode="updates"):
            for node_out in update.values():
                for m in (node_out or {}).get("messages", []):
                    for tc in getattr(m, "tool_calls", None) or []:      # ledger row as it happens
                        ctx["record"]("tool_call", tc["name"], args=json.dumps(tc["args"])[:500])
                        print(f"  [agent] {tc['name']}", flush=True)
                    if getattr(m, "type", "") == "ai":
                        last_ai = m
            if time.time() > ctx.get("deadline", 1e18):
                raise TimeoutError("attempt exceeded its 5 minute limit while still editing the schematic; "
                                   "build it in one batch_add_and_connect call and stop")
        result = {"messages": [last_ai]}
        # The BOM is derived from what is actually on the schematic, by code, not from the agent's claim.
        notes = []
        netlist = _text(await all_tools["generate_netlist"].ainvoke({"schematicPath": str(sch)}))
        (d / "netlist.txt").write_text(netlist)              # committed: what is actually connected
        by_fp = {p["kicadFootprint"]: p["partId"] for p in load_catalogue().values()}
        counts, unknown = {}, []
        for ref, value, fp in re.findall(r"^\s+(\S+): (.*?) \((.*?)\)\s*$", netlist.split("Nets (")[0], re.M):
            if fp in by_fp:
                counts[by_fp[fp]] = counts.get(by_fp[fp], 0) + 1
            else:
                unknown.append(f"{ref} ({value}, footprint '{fp}')")
                counts[f"UNKNOWN:{ref}"] = 1
        if counts:
            (d / "bom.json").write_text(json.dumps([{"partId": k, "qty": v} for k, v in counts.items()], indent=1))
            ctx["record"]("write", "phase-5/bom.json", result=f"{sum(counts.values())} parts read from the schematic")
        else:
            notes.append("the schematic has no components")
        if unknown:
            notes.append("components not in the catalogue (use only catalogue symbols AND footprints): " + ", ".join(unknown[:6]))
        said = _text(getattr(last_ai, "content", "") or "").strip()
        if said and not counts:
            notes.append("agent's last message: " + said[:300])
        # Draw visible wires for the label-connected nets (cosmetic, netlist-checked, rolled back if unsafe).
        try:
            from runner.wiring import draw_wires

            async def quiet(tool, args):
                return _text(await all_tools[tool].ainvoke(args))
            note = await draw_wires(quiet, sch, parse_erc)
        except Exception as e:
            note = f"no wires drawn: {type(e).__name__}: {e}"[:200]
        ctx["record"]("tool_call", "draw wires", result=note)
        print(f"  [kicad] draw wires: {note}", flush=True)
        # Read-back by the runner, not the agent: this is what the gate trusts.
        erc = await call("run_erc", {"schematicPath": str(sch)})
        await call("export_schematic_pdf", {"schematicPath": str(sch), "outputPath": str(d / "schematic.pdf")})
        try:                                                 # SVG is only for the web page
            await all_tools["export_schematic_svg"].ainvoke(
                {"schematicPath": str(sch), "outputPath": str(d / "schematic.svg")})
        except Exception:
            pass
        warn = [ln.strip() for ln in erc.splitlines() if "[warning]" in ln.lower()][:4]
        if warn:
            notes.append("ERC warnings: " + " | ".join(warn))
        return {"errors": parse_erc(erc), "notes": notes}


class Main(BaseModel):
    kind: str = Field(description="'tube' for long cylindrical gadgets (torch, pen); 'box' for everything else")
    wall_mm: float
    outer_d_mm: float | None = Field(None, description="tube: outer diameter")
    len_mm: float | None = Field(None, description="tube: body length along z, including the closed end")
    head_outer_d_mm: float | None = Field(None, description="tube: optional wider head diameter")
    head_len_mm: float | None = Field(None, description="tube: optional head length")
    w_mm: float | None = Field(None, description="box: width (x)")
    d_mm: float | None = Field(None, description="box: depth (y)")
    h_mm: float | None = Field(None, description="box: height (z); the box is open at the top (z = h)")


class Feature(BaseModel):
    label: str = Field(description="what it is, e.g. 'plug prong', 'diffuser dome', 'button'")
    shape: str = Field(description="'box', 'cylinder' or 'dome'")
    w: float | None = None
    d: float | None = Field(None, description="box depth, or diameter for cylinder/dome")
    h: float | None = None
    x: float = 0
    y: float = 0
    z: float = 0
    axis: str = Field("z", description="direction the feature extends from its base point: 'x', 'y' or 'z'")
    flip: bool = Field(False, description="true to extend in the negative direction of the axis")


class Enclosure(BaseModel):
    main: Main
    features: list[Feature] = Field(description="2 to 6 solid features that give the gadget its recognisable form")
    rationale: str


def mechanical(ctx):
    from forge import mech
    from forge.plan import gate_defs, load_catalogue, load_method
    d = Path(ctx["design_dir"])
    bom_file = d / "phase-5" / "bom.json"
    bom = json.loads(bom_file.read_text()) if bom_file.exists() else []
    cat = load_catalogue()
    parts = [{"part": cat[l["partId"]]["name"], **cat[l["partId"]]["dims"]} for l in bom
             if l.get("partId") in cat and cat[l["partId"]].get("dims")]
    t = gate_defs()["mechanical_fit"]["thresholds"]
    task = (_role_prompt("Mechanical", ctx) +
            "\nDesign the enclosure so that it LOOKS like this kind of gadget, not a generic container. "
            "Think about how the real product is shaped and used (a wall nightlight is a small box that sits "
            "flat against the outlet with two prongs on its back and a translucent dome or panel on the front; "
            "a torch is a tube with a wider head; a desk gadget is a low box with a button on top).\n"
            "Coordinates in mm. The main body is hollow and holds the parts: a 'box' is centred on x=0,y=0 "
            "with its base at z=0 and its open top at z=h_mm; a 'tube' runs along z from 0. Features are solid "
            "shapes placed by the x,y,z of their base centre and extend along 'axis' (use flip for the negative "
            "direction); they must touch the body. For a tube with a wider head, set head_outer_d_mm and "
            "head_len_mm on the main body instead of adding a feature.\n"
            f"Parts that must fit inside (d = widest cross-section, l = length, mm): {json.dumps(parts)}\n"
            f"Rules the gate checks: {json.dumps(t)}; the cavity is the body minus the walls; for a box its "
            "volume must be at least 1.6x the parts' volume and its longest inner side longer than the longest "
            "part plus clearance; for a tube the inner diameter must exceed the widest part plus clearance and "
            "the length must fit the parts stacked end to end plus the margins.")
    out = _model().with_structured_output(Enclosure).invoke(task, _trace(ctx, "Mechanical"))
    out_dir = d / "phase-6"
    out_dir.mkdir(parents=True, exist_ok=True)
    params = out.model_dump(exclude_none=True)
    (out_dir / "enclosure.json").write_text(json.dumps(params, indent=1))
    ctx["record"]("write", "phase-6/enclosure.json", result=json.dumps(params)[:400])
    n = mech.write_stl_solids(params, out_dir / "enclosure.stl")
    ctx["record"]("write", "phase-6/enclosure.stl", result=f"{n} triangles")
    print(f"  [mech] {params['main']['kind']} body + {[f['label'] for f in params.get('features', [])]}, {n} triangles", flush=True)
    return None


def reflect(gate_id, idea, failure, trace):
    """One short lesson from a failed gate: the root cause and what to do differently next time."""
    msg = (f"A design agent failed the '{gate_id}' gate for the idea: {idea}\n\nThe code check said: {failure}\n\n"
           "What the agent did, in order:\n" + "\n".join(trace) +
           "\n\nIn at most 3 sentences, state the most likely root cause and the concrete thing the agent "
           "must do differently on the next attempt. Be specific (part ids, tools, pin numbers, numbers). "
           "No preamble.")
    out = _model().invoke(msg, {"run_name": f"Reflect · {gate_id}", "tags": ["reflection", gate_id]})
    return _text(out.content).strip()[:700]


class BenchPart(BaseModel):
    ref: str = Field(description="reference such as R1, D1, SW1 (never U1: that is the dev board)")
    partId: str = Field(description="a partId from the bench parts list")
    value: str | None = Field(None, description="required for resistors, e.g. '220' or '10k'; else null")


class BenchNet(BaseModel):
    name: str = Field(description="short net name, e.g. 5V, GND, LED_DRV, BTN")
    pins: list[str] = Field(description="every pin joined by this net, as 'U1.<board pin>' or '<ref>.<part pin>'")
    purpose: str = Field(description="what this connection is for, in a few words")


class PinMode(BaseModel):
    pin: str = Field(description="board pin name without the 'U1.' prefix, e.g. D9 or A0")
    mode: str = Field(description="one of dout, pwm, din, din_pullup, adc")
    purpose: str


class BringUp(BaseModel):
    step: str = Field(description="what to do, e.g. 'Power over USB with nothing pressed'")
    measure: str = Field(description="where to put the meter or what to observe")
    expect: str = Field(description="the expected reading or behaviour, with units")


class BenchDesign(BaseModel):
    parts: list[BenchPart]
    nets: list[BenchNet]
    pin_modes: list[PinMode] = Field(description="one entry for every board GPIO pin that appears in a net")
    firmware: str = Field(description="a complete Arduino sketch (setup and loop) that implements the behaviour, "
                          "using exactly the pins in pin_modes")
    bringup: list[BringUp] = Field(description="3 to 6 ordered checks a person does with the built circuit")
    rationale: str = Field(description="two or three sentences: why these parts, pins and values")


def electrical_bench(ctx):
    """V1: design a benchtop circuit on the user's dev board. The model decides parts, nets, pin modes and
    firmware; code places the parts on the breadboard, routes the jumper wires and writes the artefacts."""
    from forge import bench
    settings = ctx.get("bench") or {}
    board_id, bb_id = settings.get("boardId") or "board-nano", settings.get("breadboardId") or "bb-830"
    board, breadboard, cat = bench.load_board(board_id, bb_id)
    d = Path(ctx["design_dir"])
    beh = d / "phase-3" / "behaviour.json"
    pins = [{"pin": p["name"], "can": p["caps"], **({"note": p.get("reserved") or p.get("note")} if p.get("reserved") or p.get("note") else {})}
            for p in board["pins"] if "caps" in p]
    parts = [{"partId": p["partId"], "name": p["name"], "pins": [{x["name"]: x["role"]} for x in p["pins"]],
              **({"note": p["note"]} if p.get("note") else {})} for p in cat.values() if p.get("v1Allowed") and "pins" in p and p["category"] != "dev_board"]
    task = (_role_prompt("Electrical", ctx) +
            f"\nThe user's dev board is the {board['name']} (reference U1, {board['logic_v']} V logic, powered over USB) "
            f"on a {breadboard['name']}.\n"
            f"Board power pins: U1.5V, U1.3V3, U1.GND, U1.VIN. Board GPIO pins and what each can do: {json.dumps(pins)}\n"
            f"Limits: {json.dumps(board['limits'])}\n"
            f"Bench parts you may use (use only these partIds; pins are named exactly as shown): {json.dumps(parts)}\n"
            "Rules the code will check: every part pin must be in exactly one net; there must be a net containing "
            "U1.GND, and one containing U1.5V only if a part needs the supply directly; every board GPIO pin in a net needs a pin mode "
            "it supports; do not use RX0 or TX1; every LED needs a series resistor sized for at most 20 mA from a "
            "5 V pin; no pin may carry more than 20 mA; a button input must use din_pullup (button to GND) or have "
            "its own resistor to a rail; the sketch must use exactly these pins. Do not add parts the idea does "
            "not need.\n"
            f"Behaviour the firmware must implement (from the Physics stage): {beh.read_text() if beh.exists() else '[]'}")
    out = _model().with_structured_output(BenchDesign).invoke(task, _trace(ctx, "Electrical"))
    design = out.model_dump()
    firmware = design.pop("firmware")
    design.update({"boardId": board_id, "breadboardId": bb_id})
    p5 = d / "phase-5"
    (p5 / "firmware").mkdir(parents=True, exist_ok=True)
    (p5 / "design.json").write_text(json.dumps(design, indent=1))
    ctx["record"]("write", "phase-5/design.json", result=f"{len(design['parts'])} parts, {len(design['nets'])} nets; {design['rationale']}"[:400])
    conn, problems = bench.place(design, board, breadboard, cat)
    (p5 / "connections.json").write_text(json.dumps(conn, indent=1))
    ctx["record"]("write", "phase-5/connections.json",
                  result=(f"{len(conn['parts'])} parts placed, {len(conn['wires'])} jumper wires" + ("; " + "; ".join(problems) if problems else ""))[:400])
    (p5 / "firmware" / "firmware.ino").write_text(firmware)
    ctx["record"]("write", "phase-5/firmware/firmware.ino", result=f"{len(firmware.splitlines())} lines")
    (p5 / "wiring.md").write_text(bench.wiring_table(conn))
    ctx["record"]("write", "phase-5/wiring.md")
    bom = [{"partId": board_id, "qty": 1, "ref": "U1", "reusable": True}, {"partId": bb_id, "qty": 1, "ref": "BB1", "reusable": True}]
    bom += [{"partId": p["partId"], "qty": 1, "ref": p["ref"], "value": p.get("value")} for p in design["parts"]]
    bom.append({"partId": "wire-jumper-kit", "qty": 1, "ref": "W", "reusable": True})
    (p5 / "bom.json").write_text(json.dumps(bom, indent=1))
    ctx["record"]("write", "phase-5/bom.json", result=f"{len(bom)} lines")
    print(f"  [bench] {len(conn['parts'])} parts, {len(conn['wires'])} wires on {board['name']}", flush=True)
    return None


ROLES = {"Physics": physics, "Electrical": electrical_bench, "Mechanical": mechanical, "ElectricalKiCad": electrical}
