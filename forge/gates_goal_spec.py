"""The goal-spec gate. Gates are code. The model never grades itself. Returns (passed, output, input_paths)."""
import json
from pathlib import Path

from .gates_common import _thresholds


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
