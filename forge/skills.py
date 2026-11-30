"""A crew member's skills: short sections of instructions, each given only to a gadget it applies to.

A skill is a file in roles/skills/<member>/, with a header saying when it applies, as plain facts joined by "or"
("always", "has_press or has_knob"). The facts are worked out by code from the user's choices and the goal spec;
a model never decides which skills it gets. The red team can improve one skill at a time, and a brief names the
skills it carried, so a finding can point at the one that was missing or wrong.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "roles" / "skills"
FACTS = ("always", "has_press", "has_knob", "has_display", "has_light", "has_sound", "has_sensor", "handheld",
         "on_a_surface", "battery", "usb")


def facts(ddir):
    """The facts about this gadget that skills are chosen by, from its goal spec and the user's choices."""
    from . import choices
    ddir = Path(ddir)
    out = {"always"}
    spec_f = ddir / "phase-1" / "goalspec.json"
    kinds = {i.get("kind") for i in (json.loads(spec_f.read_text()).get("interfaces", []) if spec_f.exists() else [])}
    for kind, fact in (("press", "has_press"), ("knob", "has_knob"), ("display", "has_display"), ("light", "has_light"),
                       ("sound", "has_sound"), ("sense", "has_sensor"), ("sense_light", "has_sensor")):
        if kind in kinds:
            out.add(fact)
    place = (choices.setting(ddir, "place") or "").lower()
    if re.search(r"\bhand|held|pocket|carr", place):
        out.add("handheld")
    elif place:
        out.add("on_a_surface")
    power = choices.setting(ddir, "power")
    if power in ("battery", "rechargeable"):
        out.add("battery")
    elif power == "usb":
        out.add("usb")
    return out


def _read(f):
    text = f.read_text()
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    head = dict(line.split(":", 1) for line in (m.group(1).splitlines() if m else []) if ":" in line)
    return {k.strip(): v.strip() for k, v in head.items()}, text[m.end():] if m else text


def applies(when, have):
    return any(term.strip() in have for term in when.split(" or "))


def problems():
    """Every skill names only known facts. Checked by the tests, so a typo cannot quietly drop a skill."""
    out = []
    for f in sorted(SKILLS.glob("*/*.md")):
        head, _ = _read(f)
        for term in head.get("applies_when", "").split(" or "):
            if term.strip() not in FACTS:
                out.append(f"{f.relative_to(ROOT)}: unknown fact '{term.strip()}'")
    return out


def for_member(member, have):
    """[(name, text)] of the member's skills that apply, in file order."""
    out = []
    for f in sorted((SKILLS / member.lower()).glob("*.md")):
        head, body = _read(f)
        if applies(head.get("applies_when", "always"), have):
            out.append((head.get("name", f.stem), body.strip()))
    return out
