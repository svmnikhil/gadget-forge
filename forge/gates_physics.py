"""The physics gate. Gates are code. The model never grades itself. Returns (passed, output, input_paths)."""
import json
import re
import subprocess
import sys
from pathlib import Path

from .gates_common import _thresholds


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
