"""Gates are code. The model never grades itself. Each returns (passed, output, input_paths)."""
import json
import re
import subprocess
import sys
from pathlib import Path

from .plan import load_catalogue, load_method


def _thresholds(gate_id):
    return next(g for g in load_method()["gates"] if g["gateId"] == gate_id)["thresholds"]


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
    for k in ("led_current_a", "power_w", "runtime_h", "junction_temp_c"):
        if not isinstance(r.get(k), (int, float)):
            problems.append(f"missing {k}")
    if not problems:
        if r["runtime_h"] < t["min_runtime_h"]:
            problems.append(f"runtime {r['runtime_h']:.2f}h < {t['min_runtime_h']}h")
        if r["junction_temp_c"] > t["max_junction_c"]:
            problems.append(f"junction {r['junction_temp_c']:.0f}C > {t['max_junction_c']}C")
        stated = [float(x) for x in re.findall(r"-?\d+\.?\d*", assumptions.read_text())]
        for k in ("led_current_a", "runtime_h"):
            if not any(abs(s - r[k]) <= t["parity_tol"] * abs(r[k]) for s in stated):
                problems.append(f"assumptions.md does not state {k}={r[k]:.2f} (parity)")
    return (not problems), ("; ".join(problems) or f"ok {json.dumps(r)}"), paths


def gate_electrical(design_dir, drc):
    """drc = {'errors': [...]} read back from KiCad after the agent's tool calls."""
    t = _thresholds("electrical_drc")
    d = Path(design_dir) / "phase-5"
    cat = load_catalogue()
    problems = []
    errors = drc.get("errors", ["DRC was not run"]) if drc else ["DRC was not run"]
    if len(errors) > t["max_drc_errors"]:
        problems.append(f"{len(errors)} DRC errors: " + "; ".join(map(str, errors[:5])))
    if not list(d.glob("*.kicad_sch")):
        problems.append("no schematic on disk")
    if not list(d.glob("**/*.pdf")):
        problems.append("schematic PDF export missing")
    if not (list(d.glob("**/*.gbr")) + list(d.glob("**/*.gtl"))):
        problems.append("Gerber export missing")
    bom_file = d / "bom.json"
    if not bom_file.exists():
        problems.append("bom.json missing")
    else:
        cost = 0.0
        for line in json.loads(bom_file.read_text()):
            part = cat.get(line["partId"])
            if part is None:
                problems.append(f"{line['partId']} not in catalogue")
            elif not part["v1Allowed"]:
                problems.append(f"{line['partId']} violates the V1 rule")
            else:
                cost += part["unitCost1"] * line.get("qty", 1)
        if cost > t["max_cost_qty1"]:
            problems.append(f"BOM cost {cost:.2f} > {t['max_cost_qty1']}")
    paths = [p for p in d.rglob("*") if p.is_file() and p.suffix in (".kicad_sch", ".kicad_pcb", ".json")]
    return (not problems), ("; ".join(problems) or "ok: DRC clean, exports present, BOM within V1"), paths
