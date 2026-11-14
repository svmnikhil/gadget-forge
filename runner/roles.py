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


class PhysicsFiles(BaseModel):
    calcs_py: str = Field(description="Standalone Python, stdlib only. Its LAST printed line must be "
                          "JSON with numeric keys led_current_a, power_w, runtime_h, junction_temp_c.")
    assumptions_md: str = Field(description="Markdown stating the LED, battery and efficiency. It MUST end "
                                "with the line 'Results: led_current_a = X A, runtime_h = Y h' where X and Y "
                                "are exactly the numbers the script prints (work them out by hand first; the "
                                "script must use fixed constants so its output is those same numbers).")


def physics(ctx):
    out = _model().with_structured_output(PhysicsFiles).invoke(_role_prompt("Physics", ctx), _trace(ctx, "Physics"))
    d = Path(ctx["design_dir"]) / "phase-3"
    d.mkdir(parents=True, exist_ok=True)
    (d / "calcs.py").write_text(out.calcs_py)
    ctx["record"]("write", "phase-3/calcs.py")
    (d / "assumptions.md").write_text(out.assumptions_md)
    ctx["record"]("write", "phase-3/assumptions.md")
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

    from forge.plan import load_catalogue, load_method

    gate = next(g for g in load_method()["gates"] if g["gateId"] == "electrical_drc")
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
    for stale in [sch, d / "schematic.pdf", d / "schematic.svg", d / "bom.json"]:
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
        parts = [{k: p[k] for k in ("partId", "name", "kicadSymbol", "kicadFootprint")}
                 for p in load_catalogue().values() if p["v1Allowed"]]
        task = (_role_prompt("Electrical", ctx) +
                f"\nThe empty schematic already exists at: {sch}\n"
                f"Use ONLY these parts (symbol = kicadSymbol, footprint = kicadFootprint):\n{json.dumps(parts)}\n"
                "Build the circuit with ONE batch_add_and_connect call: every component with its "
                "reference, value, footprint, a position on a 2.54 mm grid about 25 mm apart, and a "
                "nets map {pinNumber: netName} so that EVERY pin of every component is on a named net "
                "(use list_symbol_pins first if unsure of pin numbers). Use plain net labels such as "
                "BAT+, GND, SW_OUT, LED+; do not add power symbols. Then call run_erc and fix any "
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


class Enclosure(BaseModel):
    body_outer_d_mm: float = Field(description="Outer diameter of the body tube")
    head_outer_d_mm: float = Field(description="Outer diameter of the head; not smaller than the body")
    wall_mm: float = Field(description="Wall thickness, 3D-printable")
    body_len_mm: float = Field(description="Length of the body tube including the closed tail wall")
    head_len_mm: float = Field(description="Length of the head section")
    rationale: str = Field(description="One or two sentences on the choices")


def mechanical(ctx):
    from forge import mech
    from forge.plan import load_catalogue, load_method
    d = Path(ctx["design_dir"])
    bom_file = d / "phase-5" / "bom.json"
    bom = json.loads(bom_file.read_text()) if bom_file.exists() else []
    need = mech.requirements(bom, load_catalogue())
    t = next(g for g in load_method()["gates"] if g["gateId"] == "mechanical_fit")["thresholds"]
    task = (_role_prompt("Mechanical", ctx) +
            "\nDesign a 3D-printable cylindrical enclosure: a body tube with a closed tail and a wider "
            "open head, all parts stacked along the axis. Parts to hold (diameter d, length l, mm, and "
            f"which zone they sit in):\n{json.dumps(need['parts'])}\nRules the gate will check: {json.dumps(t)}. "
            "Inner diameter = outer diameter - 2 x wall. Body inner length = body length - wall and must "
            "fit the summed body part lengths plus the body margin; the head must fit its parts plus the "
            "head margin. Keep it compact.\n"
            f"Minimums computed from the parts, for the wall thickness w you choose: "
            f"body_outer_d >= {need['body_d'] + t['clearance_mm']:.1f} + 2w; "
            f"head_outer_d >= {need['head_d'] + t['clearance_mm']:.1f} + 2w; "
            f"body_len >= {need['body_l'] + t['body_margin_mm']:.1f} + w; "
            f"head_len >= {need['head_l'] + t['head_margin_mm']:.1f}. Add about 1 mm of slack to each.")
    out = _model().with_structured_output(Enclosure).invoke(task, _trace(ctx, "Mechanical"))
    out_dir = d / "phase-6"
    out_dir.mkdir(parents=True, exist_ok=True)
    params = out.model_dump()
    (out_dir / "enclosure.json").write_text(json.dumps(params, indent=1))
    ctx["record"]("write", "phase-6/enclosure.json", result=json.dumps(params)[:300])
    n = mech.write_stl(params, out_dir / "enclosure.stl")
    ctx["record"]("write", "phase-6/enclosure.stl", result=f"{n} triangles")
    print(f"  [mech] enclosure {params['body_outer_d_mm']} x {params['body_len_mm']} mm body, "
          f"{params['head_outer_d_mm']} mm head, {n} triangles", flush=True)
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


ROLES = {"Physics": physics, "Electrical": electrical, "Mechanical": mechanical}
