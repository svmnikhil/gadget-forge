"""The goal-spec gate. Gates are code. The model never grades itself. Returns (passed, output, input_paths)."""
import json
from pathlib import Path

from .gates_common import _thresholds


def scenario_problems(acc):
    """What is wrong with a list of acceptance scenarios, whatever kind of gadget they describe."""
    problems, outcomes, names = [], set(), set()
    for a in acc:
        led, show = a.get("expect_led"), (a.get("expect_show") or "").strip().lower() or None
        if led not in (None, "on", "off"):
            problems.append(f"scenario '{a.get('name')}': expect_led must be 'on' or 'off'")
        if led is None and show is None:
            problems.append(f"scenario '{a.get('name')}' expects nothing: say what the light or the display must do")
        if a.get("switch") not in (None, "on", "off") or a.get("light") not in (None, "dark", "bright"):
            problems.append(f"scenario '{a.get('name')}' uses an unknown condition")
        sense = a.get("sense") or {}
        if not isinstance(sense, dict) or any(not isinstance(v, (int, float)) or isinstance(v, bool) or not 0 <= v <= 1 for v in sense.values()):
            problems.append(f"scenario '{a.get('name')}': each sense reading is a number from 0.0 to 1.0")
        else:
            names |= set(sense)
        outcomes.add((led, show))
    if len(outcomes) < 2:
        problems.append("the scenarios do not expect different things: at least two must expect different things "
                        "(for a light, one on and one off)")
    for a in acc:
        if names and set((a.get("sense") or {})) != names and (a.get("sense") or {}):
            problems.append(f"scenario '{a.get('name')}' names different sensors from the others ({sorted(names)})")
    return problems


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
    problems += scenario_problems(acc)
    kinds = {"press", "light", "display", "knob", "sense_light", "sense", "sound", "usb"}
    have = {i.get("kind") for i in spec.get("interfaces", [])}
    if any(a.get("expect_show") for a in acc) and "display" not in have:
        problems.append("a scenario expects something on a display but no interface of kind 'display' is listed")
    if any(a.get("sense") for a in acc) and "sense" not in have:
        problems.append("a scenario gives a sensor reading but no interface of kind 'sense' is listed")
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
