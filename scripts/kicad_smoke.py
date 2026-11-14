"""Runs only the Electrical role + gate against live KiCad (no Atlas). `python -m scripts.kicad_smoke`"""
import shutil
import sys
from pathlib import Path

import forge  # noqa: F401  (loads .env)
from forge import gates
from forge.plan import load_method
from runner.roles import electrical

PROMPT = " ".join(sys.argv[1:]) or "A simple flashlight with a toggle button to click ON/OFF. 500 lumens."
d = Path(".loop/smoke").resolve()
shutil.rmtree(d, ignore_errors=True)
d.mkdir(parents=True)
gate = next(g for g in load_method()["gates"] if g["gateId"] == "electrical_drc")
log = []
ctx = {"prompt": PROMPT, "gate": gate, "attempt": 1, "recall": [], "design_dir": d,
       "record": lambda kind, label, **extra: log.append((kind, label, extra))}
rules = electrical(ctx)
print("RULES:", rules)
for kind, label, extra in log:
    print("LEDGER:", kind, label, str(extra)[:300])
passed, output, _ = gates.gate_electrical(d, rules)
print("FILES:", sorted(p.name for p in (d / "phase-5").iterdir()))
print("GATE:", "VERIFIED" if passed else "FAILED", "-", output)
