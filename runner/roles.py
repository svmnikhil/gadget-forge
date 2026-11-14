"""Role agents. Each takes ctx (prompt, gate, attempt, recall, record, design_dir).
Physics is model-only. Electrical drives KiCad over MCP and returns the DRC read-back."""
import asyncio
import json
import os
from pathlib import Path

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent


def _model():
    from langchain.chat_models import init_chat_model
    return init_chat_model(os.environ["MODEL"])


def _role_prompt(name, ctx):
    lessons = "\n".join(f"- {t}" for t in ctx["recall"]) or "(none)"
    return (f"{(ROOT / 'roles' / f'{name}.md').read_text()}\n\nIdea: {ctx['prompt']}\n"
            f"Attempt {ctx['attempt']}. Lessons recalled from earlier failed gates:\n{lessons}\n")


class PhysicsFiles(BaseModel):
    calcs_py: str = Field(description="Standalone Python, stdlib only. Its LAST printed line must be "
                          "JSON with numeric keys led_current_a, power_w, runtime_h, junction_temp_c.")
    assumptions_md: str = Field(description="Markdown stating the LED, battery, efficiency and the "
                                "same led_current_a and runtime_h numbers the script prints.")


def physics(ctx):
    out = _model().with_structured_output(PhysicsFiles).invoke(_role_prompt("Physics", ctx))
    d = Path(ctx["design_dir"]) / "phase-3"
    d.mkdir(parents=True, exist_ok=True)
    (d / "calcs.py").write_text(out.calcs_py)
    ctx["record"]("write", "phase-3/calcs.py")
    (d / "assumptions.md").write_text(out.assumptions_md)
    ctx["record"]("write", "phase-3/assumptions.md")
    return None


def electrical(ctx):
    return asyncio.run(_electrical(ctx))


async def _electrical(ctx):
    # UNTESTED against a live KiCad MCP server: tool names come from method/gates.yaml allowed_tools
    # and must be checked against the server's real tool list (print `names` below on first run).
    from langchain_mcp_adapters.client import MultiServerMCPClient
    from langgraph.prebuilt import create_react_agent

    from forge.plan import load_catalogue, load_method

    gate = next(g for g in load_method()["gates"] if g["gateId"] == "electrical_drc")
    client = MultiServerMCPClient({"kicad": {
        "command": "node", "args": [os.environ["KICAD_MCP_PATH"]], "transport": "stdio",
        "env": {"PYTHONPATH": os.environ.get("KICAD_PYTHONPATH", "")}}})
    tools = [t for t in await client.get_tools() if t.name in gate["allowed_tools"]]
    names = [t.name for t in tools]
    d = Path(ctx["design_dir"]) / "phase-5"
    d.mkdir(parents=True, exist_ok=True)
    catalogue = [p for p in load_catalogue().values() if p["v1Allowed"]]
    task = (_role_prompt("Electrical", ctx) +
            f"\nWork in the directory {d}. Use only these parts (partId, symbol, footprint):\n"
            f"{json.dumps(catalogue)}\nCreate the schematic, lay out the board, run DRC, export the "
            f"schematic PDF and Gerbers into {d}. Finish by replying with ONLY a JSON list "
            'of BOM lines: [{"partId": "...", "qty": 1}].')
    agent = create_react_agent(_model(), tools)
    result = await agent.ainvoke({"messages": [("user", task)]})
    for m in result["messages"]:
        for call in getattr(m, "tool_calls", None) or []:
            ctx["record"]("tool_call", call["name"], args=json.dumps(call["args"])[:500])
    try:
        text = result["messages"][-1].content
        bom = json.loads(text[text.index("["): text.rindex("]") + 1])
        (d / "bom.json").write_text(json.dumps(bom, indent=1))
        ctx["record"]("write", "phase-5/bom.json")
    except Exception:
        pass                      # the gate will fail on the missing BOM
    # Read DRC back ourselves: a tool call is only *sent*; this read-back is what the gate trusts.
    drc_tool = next((t for t in tools if t.name == "get_drc_violations"), None)
    if drc_tool is None:
        return None
    raw = await drc_tool.ainvoke({"severity": "error"})
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
        return {"errors": data.get("violations", data) if isinstance(data, dict) else data}
    except Exception:
        return {"errors": [f"unparseable DRC result: {str(raw)[:200]}"]}


ROLES = {"Physics": physics, "Electrical": electrical}
