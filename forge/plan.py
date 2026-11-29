"""Planning. Gates are deterministic (from method/gates.yaml). Steps may later be proposed by the
Strategist, but validate_plan() is the binding rule: code, not a prompt."""
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
GATES_FILE = ROOT / "method" / "gates.yaml"
CATALOGUE_FILE = ROOT / "catalogue" / "parts.json"


def load_method():
    return yaml.safe_load(GATES_FILE.read_text())


def load_catalogue():
    return {p["partId"]: p for p in json.loads(CATALOGUE_FILE.read_text())}


def gate_defs():
    """Every gate definition, planned or dormant, by id (thresholds and tool lists are looked up here)."""
    m = load_method()
    return {g["gateId"]: g for g in m["gates"] + m.get("dormant", [])}


def plan_gates(scope=None):
    """Same input, same plan. Returns (gates for the job doc, default steps per gate)."""
    method = load_method()
    gates, steps = [], {}
    for g in method["gates"]:
        if scope and g["gateId"] not in scope:
            continue
        gates.append({"gateId": g["gateId"], "role": g["role"], "check": g["check"],
                      "dependsOn": g["dependsOn"], "status": "pending", **({"with": g["with"]} if g.get("with") else {})})
        steps[g["gateId"]] = [dict(s) for s in g.get("steps", [])]
    return gates, steps


def validate_plan(steps):
    """Binding check on any proposed steps (e.g. from the Strategist).
    Returns (accepted, rejected) where rejected items carry a reason."""
    method = gate_defs()
    cat = load_catalogue()
    accepted, rejected = {}, []
    for gate_id, gate_steps in steps.items():
        if gate_id not in method:
            rejected += [{**s, "gateId": gate_id, "reason": "unknown gate"} for s in gate_steps]
            continue
        allowed_tools = set(method[gate_id].get("allowed_tools", []))
        for s in gate_steps:
            reason = None
            if s.get("kind") not in ("write", "tool_call"):
                reason = "kind not allowed"
            elif s.get("tool") and s["tool"] not in allowed_tools:
                reason = f"tool {s['tool']} not on the {gate_id} allowlist"
            elif s.get("partId"):
                part = cat.get(s["partId"])
                if part is None:
                    reason = f"part {s['partId']} not in catalogue"
                elif not part["v1Allowed"]:
                    reason = f"part {s['partId']} violates the V1 rule"
            if reason:
                rejected.append({**s, "gateId": gate_id, "reason": reason})
            else:
                accepted.setdefault(gate_id, []).append(s)
    return accepted, rejected
