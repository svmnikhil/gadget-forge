"""The user's design choices: a few decisions the crew offers before anything is designed, each a row of tiles.

The brief is the user's and is never changed here. A decision is about how the gadget is made, never what it is.
The crew proposes the decisions and their options once, code checks their shape, the user picks, and the picks
bind every later gate. Two decisions are always asked: where the gadget lives (Steve) and how it is powered
(Tesla). The crew cannot pick for the user.

Files, in the idea's folder: phase-0/choices.json (what was offered) and phase-0/picks.json (what was chosen).
"""
import json
import re
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

CREW = ("Steve", "Tesla", "Archie", "Linus")
REQUIRED = {"place": "Steve", "power": "Tesla"}      # decision id -> who owns it; asked for every gadget
POWER = ("usb", "battery", "rechargeable")
WALLS = ("solid", "grid", "frame")
# The shell's walls are the same choice for every gadget, so code offers it and no model writes it. A user who is
# not asked gets solid walls.
WALL_DECISION = {
    "id": "wall", "owner": "Archie", "question": "What kind of walls should the shell have?", "about": None, "standard": True,
    "options": [
        {"id": "solid", "name": "Solid walls", "line": "Closed all round. Only what you use shows.", "extra_cost_cad": 0, "size": "same",
         "sets": {"wall": "solid"}, "recommended": True},
        {"id": "grid", "name": "Grid walls", "line": "Walls of open lattice. You see the electronics inside.", "extra_cost_cad": 0, "size": "same",
         "sets": {"wall": "grid"}, "recommended": False},
        {"id": "frame", "name": "Frame only", "line": "A bare frame holds the build. Everything shows.", "extra_cost_cad": 0, "size": "smaller",
         "sets": {"wall": "frame"}, "recommended": False}]}


def with_standard(data):
    """The offered decisions with the ones code asks of every gadget added, unless the crew already offered them."""
    if any((o.get("sets") or {}).get("wall") for d in data["decisions"] for o in d["options"]) or any(d["id"] == "wall" for d in data["decisions"]):
        return data
    return {**data, "decisions": [*data["decisions"], json.loads(json.dumps(WALL_DECISION))]}
MAX_DECISIONS, MAX_WORDS = 5, {"question": 10, "name": 4, "line": 14, "about": 12}


class Sets(BaseModel):
    """What an option fixes for the code. Every field is optional."""
    power: Optional[str] = Field(None, description="for the power decision: usb, battery (cells the user replaces) or rechargeable")
    breadboardId: Optional[str] = Field(None, description="a breadboard partId from the brief, when the option changes the breadboard the build is made on")
    place: Optional[str] = Field(None, description="for the place decision: where it lives, in two or three words, e.g. 'desk, by the pot'")
    seen_from: Optional[str] = Field(None, description="for the place decision: front, above or side: where the person's eyes are")
    wall: Optional[str] = Field(None, description="leave out: the shell's wall type (solid, grid, frame) is offered to every user by the code")


class Option(BaseModel):
    id: str = Field(description="short id, unique in its decision, e.g. usb")
    name: str = Field(description="the tile's name, at most 4 words")
    line: str = Field(description="what choosing it means for the user, one line, at most 14 words")
    extra_cost_cad: Optional[float] = Field(None, ge=0, description="what this option adds to the parts cost, from catalogue prices; 0 "
                                            "if nothing; null if you do not know")
    size: str = Field("same", description="what it does to the finished size: smaller, same or larger")
    sets: Sets = Field(default_factory=Sets)
    recommended: bool = Field(False, description="true on exactly one option of each decision: the one you would pick")


class Decision(BaseModel):
    id: str = Field(description="short id, unique; 'place' and 'power' are required")
    owner: str = Field(description="whose decision this is: Steve, Tesla, Archie or Linus")
    question: str = Field(description="what the user is choosing, at most 10 words, about how it is made and never what it is")
    about: Optional[str] = Field(None, description="the few words of the user's idea that made you ask, copied exactly as they wrote "
                                 "them, at most 12 words; leave out when the question is asked of every gadget")
    options: list[Option] = Field(min_length=2, max_length=4)


class ChoiceSet(BaseModel):
    decisions: list[Decision] = Field(min_length=2, max_length=MAX_DECISIONS,
                                      description="2 to 5 decisions in all. Offer one only when its options would make gadgets "
                                                  "the user could tell apart or pay differently for.")


def files(ddir):
    d = Path(ddir) / "phase-0"
    return d / "choices.json", d / "picks.json"


def offered(ddir):
    f = files(ddir)[0]
    return json.loads(f.read_text()) if f.exists() else None


def picks(ddir):
    f = files(ddir)[1]
    return json.loads(f.read_text()) if f.exists() else None


def chosen(ddir):
    """The picked option of every decision, as [{id, owner, question, name, line, sets, extra_cost_cad}], or []."""
    off, got = offered(ddir), picks(ddir)
    if not off or not got:
        return []
    out = []
    for d in off["decisions"]:
        o = next((o for o in d["options"] if o["id"] == got["picks"].get(d["id"])), None)
        if o is None:
            raise ValueError(f"the pick for '{d['id']}' is not one of its options")
        if o:
            out.append({"id": d["id"], "owner": d["owner"], "question": d["question"], "name": o["name"], "line": o["line"],
                        "sets": {k: v for k, v in o.get("sets", {}).items() if v}, "extra_cost_cad": o.get("extra_cost_cad", 0)})
            if (got.get("said") or {}).get(d["id"]):
                out[-1]["said"] = got["said"][d["id"]]
    return out


def setting(ddir, key):
    """What the user's picks fix for `key` (power, breadboardId, place, seen_from, wall), or None."""
    return next((c["sets"][key] for c in chosen(ddir) if c["sets"].get(key)), None)


def _plain(s):
    return re.sub(r"[^a-z0-9 ]+", "", re.sub(r"\s+", " ", (s or "").lower())).strip()


def problems(data, breadboards, idea=None):
    """What is wrong with an offered set of decisions. `breadboards` is the set of breadboard partIds that exist.
    With the user's idea given, a decision's quote of it must be their own words."""
    out, ids = [], [d["id"] for d in data["decisions"]]
    if len(set(ids)) != len(ids):
        out.append("decision ids are not unique")
    for need, owner in REQUIRED.items():
        d = next((d for d in data["decisions"] if d["id"] == need), None)
        if not d:
            out.append(f"the '{need}' decision is missing; it is asked for every gadget")
        elif d["owner"] != owner:
            out.append(f"the '{need}' decision is {owner}'s")
    for d in data["decisions"]:
        where = f"decision '{d['id']}'"
        if d["owner"] not in CREW:
            out.append(f"{where}: owner must be one of {', '.join(CREW)}")
        q = d.get("about")
        if q and len(q.split()) > MAX_WORDS["about"]:
            out.append(f"{where}: the quote is over {MAX_WORDS['about']} words")
        if q and idea is not None and _plain(q) not in _plain(idea):
            out.append(f"{where}: '{q}' is not in the user's idea; quote their words exactly or leave the quote out")
        if len(d["question"].split()) > MAX_WORDS["question"]:
            out.append(f"{where}: the question is over {MAX_WORDS['question']} words")
        oids = [o["id"] for o in d["options"]]
        if len(set(oids)) != len(oids) or len({o["name"].strip().lower() for o in d["options"]}) != len(oids):
            out.append(f"{where}: two options share an id or a name")
        if sum(1 for o in d["options"] if o.get("recommended")) != 1:
            out.append(f"{where}: exactly one option is recommended")
        for o in d["options"]:
            for field in ("name", "line"):
                if len(o[field].split()) > MAX_WORDS[field]:
                    out.append(f"{where}, option '{o['id']}': {field} is over {MAX_WORDS[field]} words")
            if o.get("size", "same") not in ("smaller", "same", "larger"):
                out.append(f"{where}, option '{o['id']}': size is smaller, same or larger")
            s = o.get("sets") or {}
            if s.get("power") and s["power"] not in POWER:
                out.append(f"{where}, option '{o['id']}': power is one of {', '.join(POWER)}")
            if s.get("breadboardId") and s["breadboardId"] not in breadboards:
                out.append(f"{where}, option '{o['id']}': {s['breadboardId']} is not a breadboard in the catalogue")
            if s.get("wall") and s["wall"] not in WALLS:
                out.append(f"{where}, option '{o['id']}': wall is one of {', '.join(WALLS)}")
            if s.get("seen_from") and s["seen_from"] not in ("front", "above", "side"):
                out.append(f"{where}, option '{o['id']}': seen_from is front, above or side")
        if d["id"] == "power" and any(not (o.get("sets") or {}).get("power") for o in d["options"]):
            out.append("every option of the power decision sets power")
        if d["id"] == "place" and any(not (o.get("sets") or {}).get("place") or not (o.get("sets") or {}).get("seen_from") for o in d["options"]):
            out.append("every option of the place decision sets place and seen_from")
    return out


def gate_choices(design_dir):
    """The offered decisions have the right shape. Gates are code. Returns (passed, output, input_paths)."""
    from .tray import bench_parts
    f = files(design_dir)[0]
    if not f.exists():
        return False, "missing choices.json", [f]
    data = json.loads(f.read_text())
    ideaf = Path(design_dir) / "idea.md"
    bad = problems(data, {k for k, p in bench_parts().items() if p.get("category") == "breadboard"},
                   ideaf.read_text() if ideaf.exists() else None)
    if bad:
        return False, "; ".join(bad)[:900], [f]
    n = sum(len(d["options"]) for d in data["decisions"])
    return True, f"ok: {len(data['decisions'])} decisions, {n} options; waiting for the user to choose", [f]


def recommended(data):
    return {d["id"]: next(o["id"] for o in d["options"] if o.get("recommended")) for d in data["decisions"]}


def choose(ddir, picked, by, defaulted=(), said=None):
    """Record the user's picks. Every decision must be answered with one of its options. Returns the picks file's content."""
    off = offered(ddir)
    if not off:
        raise ValueError("no choices have been offered for this idea yet")
    if picks(ddir):
        raise ValueError("the choices for this idea are already made")
    picked, defaulted = dict(picked), list(defaulted)
    for d in off["decisions"]:
        if d.get("standard") and d["id"] not in picked:          # not asked: the plain option, and the record says so
            picked[d["id"]] = next(o["id"] for o in d["options"] if o.get("recommended"))
            defaulted.append(d["id"])
        if picked.get(d["id"]) not in [o["id"] for o in d["options"]]:
            raise ValueError(f"'{d['id']}' needs one of: {', '.join(o['id'] for o in d['options'])}")
    data = {"picks": {d["id"]: picked[d["id"]] for d in off["decisions"]}, "by": by, "defaulted": sorted(defaulted)}
    ids = {d["id"] for d in off["decisions"]}
    said = {k: str(v).strip()[:600] for k, v in (said or {}).items() if k in ids and str(v).strip()}
    if said:
        data["said"] = said
    files(ddir)[1].write_text(json.dumps(data, indent=1))
    return data


def add_option(ddir, decision_id, option):
    """A new option for a decision the user already made, when none offered is what they now ask for. It joins
    the offer as it was made: never recommended, the crew's pick stays the crew's pick."""
    f = files(ddir)[0]
    data = json.loads(f.read_text())
    d = next(d for d in data["decisions"] if d["id"] == decision_id)
    if any(o["id"] == option["id"] for o in d["options"]):
        return data
    d["options"].append({**{k: v for k, v in option.items() if v is not None}, "recommended": False, "added_later": True})
    f.write_text(json.dumps(data, indent=1))
    return data


def repick(ddir, decision_id, option_id, said=None):
    """Change one made choice; the others stay. The record keeps what it was and when it changed."""
    got, off = picks(ddir), offered(ddir)
    if not got or not off:
        raise ValueError("no choices have been made for this idea yet")
    d = next((d for d in off["decisions"] if d["id"] == decision_id), None)
    if d is None or option_id not in [o["id"] for o in d["options"]]:
        raise ValueError(f"'{option_id}' is not an option of '{decision_id}'")
    from .ledger import now
    got.setdefault("changed", []).append({"decision": decision_id, "from": got["picks"].get(decision_id), "to": option_id,
                                          "ts": now().isoformat()})
    got["picks"][decision_id] = option_id
    got["defaulted"] = [x for x in got.get("defaulted", []) if x != decision_id]
    if said:
        got.setdefault("said", {})[decision_id] = str(said).strip()[:600]
    elif decision_id in got.get("said", {}):
        del got["said"][decision_id]
    files(ddir)[1].write_text(json.dumps(got, indent=1))
    return got
