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
        snd = a.get("expect_sound")
        if snd not in (None, "beep", "silent"):
            problems.append(f"scenario '{a.get('name')}': expect_sound must be 'beep' or 'silent'")
        if led is None and show is None and snd is None:
            problems.append(f"scenario '{a.get('name')}' expects nothing: say what the light, the display or the sound must do")
        press = a.get("press") or {}
        if not isinstance(press, dict) or any(not isinstance(v, int) or isinstance(v, bool) or not 30 <= v <= 5000 for v in press.values()):
            problems.append(f"scenario '{a.get('name')}': each press is held 30 to 5000 ms")
        if a.get("switch") not in (None, "on", "off") or a.get("light") not in (None, "dark", "bright"):
            problems.append(f"scenario '{a.get('name')}' uses an unknown condition")
        sense = a.get("sense") or {}
        if not isinstance(sense, dict) or any(not isinstance(v, (int, float)) or isinstance(v, bool) or not 0 <= v <= 1 for v in sense.values()):
            problems.append(f"scenario '{a.get('name')}': each sense reading is a number from 0.0 to 1.0")
        else:
            names |= set(sense)
        outcomes.add((led, show, snd))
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
    name = (spec.get("name") or "").strip()
    if not name:
        problems.append("name is empty: give the gadget a name of 1 to 3 words for its card")
    elif len(name) > 24 or len(name.split()) > 3:
        problems.append(f"name '{name}' is too long: at most 3 words and 24 characters")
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
    if any(a.get("press") for a in acc) and "press" not in have:
        problems.append("a scenario presses a button but no interface of kind 'press' is listed")
    if any(a.get("expect_sound") for a in acc) and "sound" not in have:
        problems.append("a scenario expects a sound but no interface of kind 'sound' is listed")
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
    problems += size_limit_problems(spec, Path(design_dir))
    problems += use_problems(spec)
    if problems:
        return False, "; ".join(problems)[:900], files
    ok = (f"ok: {len(spec.get('functional', []))} requirements, {len(spec.get('constraints', []))} constraints, "
          f"{len(spec.get('interfaces', []))} user-facing interfaces, {len(acc)} acceptance scenarios")
    return True, ok, files


def use_problems(spec):
    """`use` says how a person holds and works the gadget; the layout is searched and judged against it."""
    from .ergo import DIGITS, GRIPS, OFTEN
    use = spec.get("use")
    if not use:
        return []
    out = []
    if use.get("grip") not in GRIPS:
        out.append(f"use.grip is one of {', '.join(GRIPS)}")
    pressed = {k for sc in spec.get("acceptance", []) for k in (sc.get("press") or {})}
    for c in use.get("controls") or []:
        if c.get("by") not in DIGITS or c.get("often") not in OFTEN:
            out.append(f"use.controls '{c.get('name')}': by is one of {', '.join(DIGITS)}; often is one of {', '.join(OFTEN)}")
        if pressed and c.get("name") not in pressed:
            out.append(f"use.controls names '{c.get('name')}', which no scenario presses")
    return out


def size_limit_problems(spec, ddir):
    """A size limit comes from the user's own words or choices, and must be able to hold the breadboard the build is on."""
    import re as _re
    from . import choices
    out, lim = [], spec.get("size_limit_mm")
    texts = " ".join(r.get("text", "") for r in spec.get("constraints", []))
    if not lim:
        if _re.search(r"\d+\s*(?:mm|cm)\b|\bfootprint\b|\bat most\b.*\b(?:wide|tall|long)\b", texts, _re.I):
            out.append("a constraint limits the size, but size_limit_mm is not set: give it, with where it comes from")
        return out
    src = (spec.get("size_limit_from") or "").strip()
    idea = (ddir / "idea.md").read_text() if (ddir / "idea.md").exists() else ""
    picked = {c["id"] for c in choices.chosen(ddir)}
    answers = " ".join(m for m in _answers(ddir))
    if not src or not (src.lower() in idea.lower() or src in picked or (answers and src.lower() in answers.lower())):
        out.append("size_limit_from must quote the user's idea or answer, or name the user's choice, that sets the limit; "
                   "a limit the user did not set is not a limit")
    build = ddir / "phase-1" / "build.json"
    if build.exists():
        b = json.loads(build.read_text())
        need = sorted(v for v in b["breadboard_size_mm"] if v)
        if len(need) == 3 and any(have < want for have, want in zip(sorted(lim), need)):
            out.append(f"the limit {lim} mm cannot hold the {b['breadboard']} ({' x '.join(f'{v:g}' for v in b['breadboard_size_mm'])} mm) "
                       "the user's choices build it on. Keep the limit the user set and say plainly, in the intent, that this "
                       "build cannot meet it; never change the limit to fit")
    return out


def _answers(ddir):
    """The user's own words in this idea's conversation, when the gate can read them (the session passes them in)."""
    f = ddir / "phase-1" / "answers.txt"
    return [f.read_text()] if f.exists() else []
