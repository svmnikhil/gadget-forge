"""A forge session driven from outside: Claude (in the desktop app) does the design thinking, this module
does everything else. There is no model call anywhere in Gadget Forge.

    start()  -> a job on its own branch
    brief()  -> what the current gate needs: role, task, reference data, the schema to fill, past failures
    submit() -> code writes the artefacts, runs the gate, records the ledger, commits, moves on
    merge()  -> human approval for a change to an existing idea

State lives in the ledger (jobs and actions), so a session can stop at any point and pick up later.
"""
import json
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Optional

from bson import ObjectId
from pydantic import BaseModel, Field, ValidationError

from . import bench, choices, gitops, hashes, ledger, paths, thread
from . import gates as gate_checks
from .learnings import write_learning
from .plan import gate_defs, plan_gates

MAX_ATTEMPTS = 4
OWNER = "claude-desktop"
ROOT = Path(__file__).resolve().parent.parent


# ---- what each gate asks for ---------------------------------------------------------------------------

class Scenario(BaseModel):
    name: str = Field(description="short name, e.g. 'button pressed' or 'dark room'")
    switch: Optional[str] = Field(None, description="'on' or 'off' if the gadget has a switch or button, else null")
    light: Optional[str] = Field(None, description="'dark' or 'bright' if it senses ambient light, else null")
    knob: Optional[float] = Field(None, description="0.0 (fully down) to 1.0 (fully up) if it has a knob, else null")
    sense: Optional[dict[str, float]] = Field(None, description="readings of any other sensor in this situation, by a short name "
                                              "you choose, each 0.0 (bottom of its range) to 1.0 (top), e.g. {'moisture': 0.15}; else null")
    press: Optional[dict[str, int]] = Field(None, description="buttons held in this situation, by a short name you choose for each "
                                            "button, and for how many milliseconds, held one after the other, e.g. {'up': 800}; else null")
    expect_led: Optional[str] = Field(None, description="'on' or 'off': what the light must do in this situation; null if the gadget has no light")
    expect_sound: Optional[str] = Field(None, description="'beep' if the gadget must make a sound in this situation, 'silent' if it must not; "
                                        "null if it has no sound or it does not matter")
    expect_show: Optional[str] = Field(None, description="what the display must show in this situation, in a few words, e.g. 'sad face'; "
                                       "null if the gadget has no display")


class Requirement(BaseModel):
    id: str = Field(description="short unique id, e.g. F1, C1, I1")
    text: str = Field(description="one testable sentence")


class Interface(BaseModel):
    id: str
    kind: str = Field(description="press, light, display, knob, sense_light, sense (any other sensor), sound or usb")
    need: str = Field(description="what the user must be able to do or perceive, e.g. 'press the button with one finger'")


class GoalSpec(BaseModel):
    name: Optional[str] = Field(None, description="what to call the gadget on its card: 1 to 3 words, at most 24 characters, "
                                "the way a person would name it to a friend, e.g. 'Plant Buddy', 'Pocket Pong', 'Desk Lamp'. "
                                "Use the user's own name for it if they gave one")
    intent: str = Field(description="one sentence: what this gadget is for")
    size_limit_mm: Optional[list[float]] = Field(None, min_length=3, max_length=3, description="the largest the finished gadget may be, "
                                                 "[width, depth, height] in mm, if the idea, the user's answers or the place it lives "
                                                 "limit it; else null. The body is held to it")
    size_limit_from: Optional[str] = Field(None, description="where the limit comes from: the exact words of the user's idea or "
                                           "answer that set it, or the id of the user's choice that set it. Required with a limit")
    use_context: str = Field(description="where it lives and how it is used: bench, wall, desk; who touches it and when")
    use: Optional[dict] = Field(None, description="how a person holds and works it, for the layout: {grip: two_hands | one_hand | "
                                "none (it stands, a finger comes to it), controls: [{name: the button's name as the scenarios press "
                                "it, by: left_thumb | right_thumb | either_thumb | finger, often: constantly | often | rarely}]}. "
                                "Give it whenever a person presses or turns anything")
    functional: list[Requirement] = Field(description="2 to 5 functional requirements, each testable")
    constraints: list[Requirement] = Field(description="0 to 4 constraints (cost, size, power), each testable")
    interfaces: list[Interface] = Field(description="every point where a person meets the gadget")
    acceptance: list[Scenario] = Field(description="2 to 4 scenarios; each states what the gadget must do (expect_led, expect_show or both), and at least two must expect different things")


class Judged(BaseModel):
    requirement: str = Field(description="the exact text of one functional requirement or constraint, or one interface's `need`, copied from the goal spec")
    met: str = Field(description="yes, no, or cannot_tell (the files do not show it either way)")
    evidence: str = Field(description="the file of the design you judged it by, e.g. phase-5/design.json or phase-6/checks.json")
    note: str = Field("", description="one line: what in that file shows it")


class Finding(BaseModel):
    owner: str = Field(description="the gate that must fix it: goal_spec, physics_calcs, electrical_bench, firmware_bench or body_bench")
    what: str = Field(description="what is wrong, in one plain sentence a user would understand")
    measured: str = Field(description="what you read or measured, and in which file: a number, a missing part, a check's own words")
    blocking: bool = Field(description="true only if the gadget would not do what the spec says, or a person could not use it as the spec says")


class Acceptance(BaseModel):
    checked: list[Judged] = Field(description="one entry for every functional requirement, constraint and interface of the goal spec")
    findings: list[Finding] = Field(default_factory=list, description="what is wrong with the gadget as a whole; empty if nothing")
    verdict: str = Field(description="accept, or send_back when any finding blocks")
    summary: str = Field(description="two or three plain sentences for the user: does the gadget do what they asked, and what should they know")


class PhysicsDesign(BaseModel):
    calcs_py: str = Field(description="Standalone Python, standard library only, fixed constants. Its LAST printed line "
                          "must be JSON with numeric keys led_current_a (or load_current_a, the whole gadget's draw, when it has no LED), power_w, runtime_h, junction_temp_c. "
                          "runtime_h must be null if the gadget has no battery (USB powered).")
    assumptions_md: str = Field(description="Markdown stating the LED, supply and assumptions. It MUST end with the line "
                                "'Results: led_current_a = X A, runtime_h = Y h' (load_current_a if that is the key you printed) using exactly the numbers the script "
                                "prints (leave out runtime_h if there is no battery).")


class BenchPart(BaseModel):
    ref: str = Field(description="reference such as R1, D1, SW1 (never U1: that is the dev board)")
    partId: str = Field(description="a partId from the bench parts list in the brief")
    value: Optional[str] = Field(None, description="required for resistors, e.g. '220' or '10k'; else null")


class BenchNet(BaseModel):
    name: str = Field(description="short net name, e.g. 5V, GND, LED_DRV, BTN")
    pins: list[str] = Field(description="every pin joined by this net, as 'U1.<board pin>' or '<ref>.<part pin>'")
    purpose: str = Field(description="what this connection is for, in a few words")


class PinMode(BaseModel):
    pin: str = Field(description="board pin name without 'U1.', e.g. D9 or A0")
    mode: str = Field(description="one of dout, pwm, din, din_pullup, adc, i2c (a bus pin wired to a module's SDA or SCL)")
    purpose: str
    reads: Optional[str] = Field(None, description="for an adc pin wired to a sensor: the scenario sense name it reads, e.g. 'moisture'; "
                                 "for a din_pullup pin wired to a button: the name scenarios press it by, e.g. 'up'; for the output pin "
                                 "driving a buzzer or speaker: 'sound'; else null")
    volts_at_0: Optional[float] = Field(None, description="for a pin that reads a sensor: the volts on this pin when the scenario reading is 0.0, "
                                        "from the sensor's datasheet (e.g. bone dry); else null")
    volts_at_1: Optional[float] = Field(None, description="the volts on this pin when the scenario reading is 1.0 (e.g. in water). Lower than "
                                        "volts_at_0 for a sensor whose output falls as the reading rises")


class BringUp(BaseModel):
    step: str
    measure: str
    expect: str


class BenchDesign(BaseModel):
    parts: list[BenchPart]
    nets: list[BenchNet]
    pin_modes: list[PinMode] = Field(description="one entry for every board GPIO pin that appears in a net")
    bringup: list[BringUp] = Field(description="3 to 6 ordered checks a person does with the built circuit and a multimeter")
    rationale: str = Field(description="two or three sentences: why these parts, pins and values")


class FirmwareDesign(BaseModel):
    firmware: str = Field(description="a complete Arduino sketch (setup and loop) implementing the behaviour, using exactly "
                          "the pins in the brief, each in the mode given")
    rationale: str = Field(description="two or three sentences: how the sketch meets each scenario")


class ApertureChoice(BaseModel):
    ref: str = Field(description="the part reference from the proposal, e.g. SW1")
    treatment: str = Field(description="hole (opening sized to the part), window (oversized opening), or none (covered)")
    diameter_mm: Optional[float] = Field(None, description="override the opening diameter; null keeps the proposal's")


class CoverDesign(BaseModel):
    clearance_mm: float = Field(6.0, ge=3, le=15, description="air gap between the tallest obstacle and the cover ceiling")
    apertures: list[ApertureChoice] = Field(description="one entry per part in the proposal; copy the proposal unchanged "
                                            "unless the idea itself calls for a different exposure")
    rationale: str = Field(description="one or two sentences: why these exposures fit the idea")


class BodyPiece(BaseModel):
    name: str = Field(description="short name of this printed piece, e.g. base, lid, face")
    file: str = Field(description="the STL you exported for this piece into the work folder: a file name only, e.g. base.stl")
    purpose: str = Field(description="what this piece does, in a few words")


class BodyOpening(BaseModel):
    for_ref: str = Field(description="what the opening is for: the part's reference first, e.g. 'DS1' or 'U1 USB'")
    piece: str = Field(description="the name of the piece the opening is in")
    size_mm: list[float] = Field(description="[width, height] of the opening, as seen from outside")
    center_mm: Optional[list[float]] = Field(None, min_length=3, max_length=3, description="the opening's centre [x, y, z] in your model, on the outside surface")
    face: str = Field(description="which way the opening looks out of the body: +x, -x, +y, -y, +z or -z")
    why: str = Field(description="what a person does through it, in a few words")


AXES = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}


class BreadboardSeat(BaseModel):
    min_mm: list[float] = Field(min_length=3, max_length=3, description="the lowest [x, y, z] corner of the space the breadboard itself fills, in your model's coordinates")
    max_mm: list[float] = Field(min_length=3, max_length=3, description="the highest [x, y, z] corner of that space")
    top_faces: str = Field(description="the direction the breadboard's top (the side with the parts) faces: +x, -x, +y, -y, +z or -z")
    usb_end: str = Field(description="the direction the board's USB socket points, along the breadboard's length: +x, -x, +y, -y, +z or -z")


class BodyBay(BaseModel):
    ref: str = Field(description="the part that sits here: one listed in where_things_are.on_leads, e.g. 'BT1'")
    min_mm: list[float] = Field(min_length=3, max_length=3, description="the lowest [x, y, z] corner of the space the part fills, in your model's coordinates")
    max_mm: list[float] = Field(min_length=3, max_length=3, description="the highest [x, y, z] corner of that space")


class BodyDesign(BaseModel):
    breadboard_seat: BreadboardSeat = Field(description="exactly where the breadboard sits in the body, so the finished product can be shown and checked as one thing")
    bays: list[BodyBay] = Field(default_factory=list, description="where each part on its own leads sits in the body (a battery pack, a "
                                "holder): one bay for every part in where_things_are.on_leads, at least its size, inside the body and empty")
    source: str = Field("body.sc", description="the Solidcraft design you saved in the work folder: a file name only")
    pieces: list[BodyPiece] = Field(min_length=1, max_length=6, description="every piece that is printed, one STL each")
    openings: list[BodyOpening] = Field(description="one for every part a person sees, touches or plugs into")
    how_it_goes_together: list[str] = Field(min_length=2, max_length=8, description="ordered steps a person follows to put the build into the body")
    rationale: str = Field(description="two or three sentences: why this shape suits how the gadget is used")


def body_folder():
    """Where Archie's Solidcraft may read and write during this turn. The runner starts Solidcraft with this one
    folder allowed, so the path is the same on both sides."""
    run = os.environ.get("GF_RUN_ID")
    d = Path(os.environ["GF_BODY_DIR"]) if os.environ.get("GF_BODY_DIR") else \
        (paths.data() / "runs" / run / "body") if run else (paths.data() / "work" / "body")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _role_text(gate, ddir=None):
    """The instructions of every crew member who works at this gate: its role, then anyone listed under `with`. With
    the design's folder, each member's skills that apply to this gadget follow their role."""
    from . import skills
    have = skills.facts(ddir) if ddir else {"always"}
    at = skills.GATES.get(gate.get("check"))
    parts = []
    for name in [gate["role"], *gate.get("with", [])]:
        f = ROOT / "roles" / f"{name}.md"
        if f.exists():
            parts.append(f.read_text().strip())
        everything = set(skills.FACTS) - {"on_screens"}          # with no design to judge by, nothing is held back
        parts += [text for _, text in skills.for_member(name, have if ddir else everything, at)]
    return "\n\n".join(parts)


def _skill_names(gate, ddir):
    from . import skills
    have = skills.facts(ddir)
    at = skills.GATES.get(gate.get("check"))
    return {"facts": sorted(have), "gate": at,
            "skills": [n for name in [gate["role"], *gate.get("with", [])] for n, _ in skills.for_member(name, have, at)]}


SCHEMAS = {"gate_acceptance": Acceptance, "gate_choices": choices.ChoiceSet, "gate_goal_spec": GoalSpec, "gate_physics": PhysicsDesign, "gate_electrical_bench": BenchDesign, "gate_firmware_bench": FirmwareDesign,
           "gate_mechanical_bench": CoverDesign, "gate_body": BodyDesign}
RUN = {"gate_acceptance": gate_checks.gate_acceptance, "gate_choices": choices.gate_choices, "gate_goal_spec": gate_checks.gate_goal_spec, "gate_physics": gate_checks.gate_physics, "gate_electrical_bench": gate_checks.gate_electrical_bench,
       "gate_firmware_bench": gate_checks.gate_firmware_bench,
       "gate_mechanical_bench": gate_checks.gate_mechanical_bench, "gate_body": gate_checks.gate_body}


def _write_choices(design, ddir, record, _job, db=None):
    f = choices.files(ddir)[0]
    f.parent.mkdir(parents=True, exist_ok=True)
    data = choices.with_standard(design.model_dump())
    f.write_text(json.dumps(data, indent=1))
    record("write", "phase-0/choices.json", result=", ".join(d["question"] for d in data["decisions"])[:400])


def _write_spec(design, ddir, record, _job, db=None):
    d = ddir / "phase-1"
    d.mkdir(parents=True, exist_ok=True)
    if db is not None:                       # what the gate needs to judge a size limit: the user's words and the board it is built on
        from . import thread
        from .tray import bench_parts
        said = [m["text"] for m in thread.messages(db, _job["createdBy"], _job["ideaSlug"]) if m.get("role") == "user" and m.get("source") != "system"]
        (d / "answers.txt").write_text("\n".join(said))
        _b, bb = _bench_ids(db, _job["createdBy"], ddir)
        part = bench_parts()[bb]
        (d / "build.json").write_text(json.dumps({"breadboard": part["name"], "breadboard_size_mm": (part.get("mech") or {}).get("bbox") or []}))
    spec = design.model_dump()
    (d / "goalspec.json").write_text(json.dumps(spec, indent=1))
    record("write", "phase-1/goalspec.json", result=f"{design.intent}"[:300])
    b = ddir / "phase-3"
    b.mkdir(parents=True, exist_ok=True)
    (b / "behaviour.json").write_text(json.dumps([a.model_dump(exclude_none=True) for a in design.acceptance], indent=1))
    record("write", "phase-3/behaviour.json", result=f"{len(design.acceptance)} acceptance scenarios")


def _write_physics(design, ddir, record, _job):
    d = ddir / "phase-3"
    d.mkdir(parents=True, exist_ok=True)
    (d / "calcs.py").write_text(design.calcs_py)
    record("write", "phase-3/calcs.py")
    (d / "assumptions.md").write_text(design.assumptions_md)
    record("write", "phase-3/assumptions.md")


def _bench_ids(db, user, ddir=None):
    """The board and breadboard the build is made on: the user's bench, unless a design choice names another breadboard."""
    s = db.settings.find_one({"_id": user}) or {}
    picked = choices.setting(ddir, "breadboardId") if ddir else None
    return s.get("boardId") or "board-nano", picked or s.get("breadboardId") or "bb-830"


def _layout_options(ddir, design, fixed=None):
    """The best few ways to lay this design out for the person who uses it (see ergo.py)."""
    from . import ergo, skills
    board, breadboard, cat = bench.load_board(design.get("boardId", "board-nano"), design.get("breadboardId", "bb-830"))
    specf = ddir / "phase-1" / "goalspec.json"
    spec = json.loads(specf.read_text()) if specf.exists() else {}
    return ergo.options(design, board, breadboard, cat, spec, skills.facts(ddir), choices.setting(ddir, "seen_from"), fixed=fixed)


def _layout(ddir, wishes=None, design=None):
    """Where parts go along the breadboard: the best-scoring arrangement for the person who uses it, with anything
    Archie has asked for by name held fixed."""
    f = ddir / "phase-5" / "layout.json"
    saved = {**(json.loads(f.read_text()).get("wishes", {}) if f.exists() else {}), **(wishes or {})}
    design = design or json.loads((ddir / "phase-5" / "design.json").read_text())
    found = _layout_options(ddir, design, fixed=saved)
    best = found["options"][0] if found["options"] else None
    return {"wishes": {**(best["moves"] if best else {}), **saved},
            **({"chosen": {"by": "the layout search", "score": best["score"], "seat": best["seat"], "why": best["why"],
                           "use": found["use"], "tried": found["tried"]}} if best else {}),
            **({"asked_by_archie": sorted(saved)} if saved else {})}


def layout(db, job_id, moves):
    """Archie moves parts along the breadboard before shaping the body. `moves` is {ref: {"to": usb_end | middle |
    far_end, "half": top | bottom}}. Code places everything again and reruns every wiring check; the pins, nets and
    firmware do not change. Only at the body gate, and only if the wiring still passes."""
    import tempfile
    job = _job(db, job_id)
    _on_branch(job)
    _idx, gate, _sysh = _current(db, job)
    if gate is None or gate["check"] != "gate_body":
        return {"moved": False, "reason": "parts are moved at the body gate, after the wiring and firmware have passed"}
    ddir = gitops.design_dir(job["createdBy"], job["ideaSlug"])
    design = json.loads((ddir / "phase-5" / "design.json").read_text())
    refs = {p["ref"] for p in design["parts"]}
    bad = [f"{r}: not a part of this design" for r in moves if r not in refs]
    bad += [f"{r}: 'to' is one of {', '.join(bench.ZONES)}" for r, m in moves.items() if m.get("to") not in (None, *bench.ZONES)]
    bad += [f"{r}: 'half' is top or bottom" for r, m in moves.items() if m.get("half") not in (None, "top", "bottom")]
    if bad or not moves:
        return {"moved": False, "reason": "; ".join(bad) or "no moves given"}
    board, breadboard, cat = bench.load_board(design.get("boardId", "board-nano"), design.get("breadboardId", "bb-830"))
    lay = _layout(ddir, {r: {k: v for k, v in m.items() if k in ("to", "half") and v} for r, m in moves.items()}, design)
    conn, problems = bench.place(design, board, breadboard, cat, layout=lay)
    with tempfile.TemporaryDirectory(prefix="gf-layout-") as tmp:
        trial = Path(tmp) / "d"
        shutil.copytree(ddir, trial, ignore=shutil.ignore_patterns("phase-6"))
        (trial / "phase-5" / "connections.json").write_text(json.dumps(conn, indent=1))
        passed, output, _ = gate_checks.gate_electrical_bench(trial)
        if problems or not passed:
            return {"moved": False, "reason": ("; ".join(problems) + " " if problems else "") + ("" if passed else output),
                    "nothing_changed": True}
        shutil.copyfile(trial / "phase-5" / "checks.json", ddir / "phase-5" / "checks.json")
    (ddir / "phase-5" / "connections.json").write_text(json.dumps(conn, indent=1))
    asked = {r: lay["wishes"][r] for r in lay.get("asked_by_archie", [])}
    (ddir / "phase-5" / "layout.json").write_text(json.dumps({"wishes": asked, "by": "Archie"}, indent=1))
    (ddir / "phase-5" / "wiring.md").write_text(bench.wiring_table(conn))
    sha = gitops.commit(f"{job['ideaSlug']}: Archie moved {', '.join(sorted(moves))} on the breadboard; wiring rechecked",
                        only=[ddir / "phase-5"])
    db.actions.insert_one({"jobId": job["_id"], "gateId": "body_bench", "kind": "plan", "label": "parts moved on the breadboard",
                           "status": "verified", "attempt": _attempt(db, job, gate), "planned": False, "ts": ledger.now(),
                           "commitSha": sha, "result": json.dumps(moves)[:400]})
    return {"moved": True, "wiring": output[:200], "where_things_are": brief(db, job_id).get("where_things_are"),
            "next": "Model the body around these positions. Moving again later changes them again."}


def _write_bench(design, ddir, record, job, db=None):
    board_id, bb_id = _bench_ids(db, job["createdBy"], ddir)
    board, breadboard, cat = bench.load_board(board_id, bb_id)
    data = design.model_dump()
    data.update({"boardId": board_id, "breadboardId": bb_id})
    p5 = ddir / "phase-5"
    p5.mkdir(parents=True, exist_ok=True)
    (p5 / "design.json").write_text(json.dumps(data, indent=1))
    record("write", "phase-5/design.json", result=f"{len(data['parts'])} parts, {len(data['nets'])} nets; {data['rationale']}"[:400])
    conn, problems = bench.place(data, board, breadboard, cat, layout=_layout(ddir, design=data))
    (p5 / "connections.json").write_text(json.dumps(conn, indent=1))
    record("write", "phase-5/connections.json",
           result=(f"{len(conn['parts'])} parts placed, {len(conn['wires'])} jumper wires" + ("; " + "; ".join(problems) if problems else ""))[:400])
    (p5 / "wiring.md").write_text(bench.wiring_table(conn))
    record("write", "phase-5/wiring.md")
    bom = [{"partId": board_id, "qty": 1, "ref": "U1", "reusable": True}, {"partId": bb_id, "qty": 1, "ref": "BB1", "reusable": True}]
    bom += [{"partId": p["partId"], "qty": 1, "ref": p["ref"], "value": p.get("value")} for p in data["parts"]]
    bom.append({"partId": "wire-jumper-kit", "qty": 1, "ref": "W", "reusable": True})
    (p5 / "bom.json").write_text(json.dumps(bom, indent=1))
    record("write", "phase-5/bom.json", result=f"{len(bom)} lines")


def _write_firmware(design, ddir, record, job, db=None):
    d = ddir / "phase-5" / "firmware"
    d.mkdir(parents=True, exist_ok=True)
    (d / "firmware.ino").write_text(design.firmware)
    record("write", "phase-5/firmware/firmware.ino", result=f"{len(design.firmware.splitlines())} lines; {design.rationale}"[:400])


def _write_cover(design, ddir, record, job, db=None):
    from . import cover
    from .tray import bench_parts, printers
    conn = json.loads((ddir / "phase-5" / "connections.json").read_text())
    settings = (db.settings.find_one({"_id": job["createdBy"]}) or {}) if db is not None else {}
    printer = printers().get(settings.get("printerId")) or printers()["generic-220"]
    choices = [c.model_dump() for c in design.apertures]
    meta = cover.write_all(ddir, conn, bench_parts(), printer, design.clearance_mm, choices, record)
    record("plan", "cover route", result=f"{meta['route']}: {design.rationale}"[:300])


def _user_printer(db, user):
    """The user's printer; a forge with nobody present prints on the owner's (the demo user's)."""
    from .tray import printers
    for who in (user, "demo"):
        pid = ((db.settings.find_one({"_id": who}) or {}) if db is not None else {}).get("printerId")
        if pid in printers():
            return printers()[pid]
    return printers()["generic-220"]


def _write_body(design, ddir, record, job, db=None):
    """Copy what Archie saved in the work folder into the design: the Solidcraft file, one mesh per piece, a STEP
    beside any mesh that has one, and a picture drawn from the saved design."""
    from . import solidcraft
    work, d = body_folder(), ddir / "phase-6"
    d.mkdir(parents=True, exist_ok=True)
    for old_file in list(d.glob("*.stl")) + list(d.glob("*.step")) + list(d.glob("*.sc")) + list(d.glob("*.png")):
        old_file.unlink()

    def bring(name, kinds):
        if Path(name).name != name or Path(name).suffix.lower() not in kinds:
            raise ValueError(f"'{name}' must be a file name ending in {' or '.join(kinds)}, with no folder")
        src = work / name
        if not src.is_file():
            raise ValueError(f"{name} is not in the work folder; save or export it there with Solidcraft first")
        shutil.copyfile(src, d / name)
        record("write", f"phase-6/{name}", result=f"{src.stat().st_size} bytes")

    bring(design.source, (".sc",))
    for piece in design.pieces:
        bring(piece.file, (".stl",))
        step = Path(piece.file).with_suffix(".step").name
        if (work / step).is_file():
            bring(step, (".step",))
    data = design.model_dump()
    data["printerId"] = _user_printer(db, job["createdBy"])["printerId"]
    (d / "body.json").write_text(json.dumps(data, indent=1))
    record("write", "phase-6/body.json", result=f"{len(data['pieces'])} piece(s), {len(data['openings'])} opening(s); {data['rationale']}"[:400])
    if solidcraft.picture(d / design.source, d / "body.png"):
        record("write", "phase-6/body.png")


def _write_acceptance(design, ddir, record, job, db=None):
    d = ddir / "phase-7"
    d.mkdir(parents=True, exist_ok=True)
    (d / "acceptance.json").write_text(json.dumps(design.model_dump(), indent=1))
    record("write", "phase-7/acceptance.json", result=f"{design.verdict}: {design.summary}"[:400])


WRITE = {"gate_acceptance": _write_acceptance, "gate_choices": _write_choices, "gate_goal_spec": _write_spec, "gate_physics": _write_physics, "gate_electrical_bench": _write_bench, "gate_firmware_bench": _write_firmware,
         "gate_mechanical_bench": _write_cover, "gate_body": _write_body}


RUBRIC = {
    "goal_spec": ["Does every acceptance scenario follow from the idea as the user stated it?",
                  "Is anything a user would obviously expect missing from the interfaces?"],
    "physics_calcs": ["Are the constants real for the named parts, not convenient?",
                      "Would the numbers change if the gadget ran for an hour?"],
    "design_choices": ["Does any option change what the gadget is or does, instead of how it is made?",
                       "Would the user notice or pay for the difference between the options of each decision?",
                       "Is a decision missing that will shape this gadget more than one that was asked?"],
    "body_bench": ["Looking at the picture: would a person know which way up it goes and where to look?",
                   "Can every part a person meets be reached or seen through its opening, and can the build be put in and taken out?",
                   "Is the shape made for this gadget's use, or is it a box around the parts?"],
    "firmware_bench": ["Does the sketch do what every acceptance scenario says, and nothing the idea did not ask for?",
                       "Would it behave on a real board: debounced inputs, a known state at power-up, no input missed while an output is busy?",
                       "What did the simulator not prove, and does the result say so?"],
    "electrical_bench": ["Does the wiring implement every acceptance scenario, not just pass checks?",
                         "Is any pin or part doing something the spec never asked for?",
                         "Would a first-time builder wire this from the table without guessing?"],
    "mechanical_bench": ["Looking at the renders: can a hand actually use every interface through the cover?",
                         "Does anything in the renders look thin, floating or misaligned? State it as a measurable claim.",
                         "Would the cover survive being opened fifty times?"],
}


# ---- helpers -------------------------------------------------------------------------------------------

def _job(db, job_id):
    job = db.jobs.find_one({"_id": ObjectId(str(job_id))})
    if not job:
        raise ValueError(f"no job {job_id}")
    return job


def _on_branch(job):
    """Every step that writes a job's design works on that job's own branch, made now if starting it was cut short."""
    if job["branch"] in gitops.git("branch", "--list", job["branch"]):
        gitops.use(job["branch"])
    else:
        gitops.ensure_branch(job["branch"], job["createdBy"], job["ideaSlug"], job["prompt"], fresh=job.get("kind") == "version")


def _idea_text(job):
    f = gitops.design_dir(job["createdBy"], job["ideaSlug"]) / "idea.md"
    return f.read_text().strip() if f.exists() else job["prompt"]


def _current(db, job):
    """-> (index, gate, system hashes) of the first gate that still needs work, or (None, None, None)."""
    ddir = gitops.design_dir(job["createdBy"], job["ideaSlug"])
    for i, gate in enumerate(job["gates"]):
        if gate["check"] == "human":
            return i, gate, {}
        sysh = hashes.system_hashes(gate["dependsOn"], ddir)
        if ledger.gate_cache_hit(db, job["_id"], gate["gateId"], sysh):
            continue
        return i, gate, sysh
    return None, None, None


def _attempt(db, job, gate):
    """This gate's attempt number, counted since the job was last carried on after stopping."""
    q = {"jobId": job["_id"], "gateId": gate["gateId"], "kind": "gate", "status": {"$in": ["verified", "failed"]}}
    last = db.actions.find_one({"jobId": job["_id"], "gateId": gate["gateId"], "kind": "plan", "label": {"$regex": "^carried on"}},
                               sort=[("ts", -1)])
    if last:
        q["ts"] = {"$gt": last["ts"]}
    return 1 + db.actions.count_documents(q)


def first_design(db, user, slug):
    """The job that makes a project's first version, while the project has none: what carrying on means for it."""
    idea = db.ideas.find_one({"userId": user, "slug": slug}) or {}
    if idea.get("mainSha"):
        return None
    return db.jobs.find_one({"createdBy": user, "ideaSlug": slug, "kind": {"$in": ["new", "version"]}}, sort=[("createdAt", -1)])


def carry_on(db, job_id, by="user"):
    """Reopen a project's first design where it stopped: the same job, branch, choices and passed stages, and the
    stage it stopped at gets a fresh set of attempts. Any other open job on the project is closed: there is only
    one first design."""
    job = _job(db, job_id)
    if job.get("kind") not in ("new", "version") or first_design(db, job["createdBy"], job["ideaSlug"]) is None:
        return {"carried_on": False, "reason": "only a project's first design, before it has a version, is carried on this way"}
    close = lambda: db.jobs.update_many({"createdBy": job["createdBy"], "ideaSlug": job["ideaSlug"], "_id": {"$ne": job["_id"]},
                                         "status": {"$nin": ["done", "failed", "cancelled"]}}, {"$set": {"status": "cancelled"}}).modified_count
    if job["status"] not in ("failed", "cancelled"):
        return {"carried_on": False, "jobId": str(job["_id"]), "reason": f"it is {job['status']}, not stopped",
                "closed_other_jobs": close()}
    _on_branch(job)
    _i, gate, _h = _current(db, job)
    if gate is not None:
        db.actions.insert_one({"jobId": job["_id"], "gateId": gate["gateId"], "kind": "plan", "label": f"carried on by {by}",
                               "status": "verified", "attempt": 0, "planned": False, "ts": ledger.now()})
        ledger.set_gate_status(db, job["_id"], gate["gateId"], "pending")
    ledger.set_job(db, job["_id"], status="running", runnerId=OWNER)
    closed = close()
    return {"carried_on": True, "jobId": str(job["_id"]), "slug": job["ideaSlug"], "gate": gate and gate["gateId"],
            "kind": job["kind"], "gates": [g["gateId"] for g in job["gates"]],
            "attempts": MAX_ATTEMPTS, "closed_other_jobs": closed,
            "next": f"Call forge_brief('{job['_id']}') and work from {gate and gate['gateId']}: the user's choices and every "
                    "stage that passed are kept."}


def _land(db, job, note):
    """The job's design becomes the idea's current version on main. Every version is kept: its number, the commit
    it landed as, and what made it (the first design, a change, or a clean new version)."""
    sha = gitops.merge_to_main(job["branch"])
    db.actions.insert_one({"jobId": job["_id"], "gateId": None, "kind": "commit", "label": note, "status": "verified",
                           "commitSha": sha, "attempt": 1, "planned": False, "ts": ledger.now()})
    first = db.jobs.find_one({"createdBy": job["createdBy"], "ideaSlug": job["ideaSlug"]}, sort=[("createdAt", 1)])
    idea = db.ideas.find_one({"userId": job["createdBy"], "slug": job["ideaSlug"]}) or {}
    n = len(idea.get("versions") or []) + 1
    from . import views
    spec = views.branch_json(job, "phase-1/goalspec.json") or {}
    name = (spec.get("name") or "").strip()[:views.NAME_MAX] or idea.get("name") or views.short_name(first["prompt"])
    db.ideas.update_one({"userId": job["createdBy"], "slug": job["ideaSlug"]},
                        {"$set": {"mainSha": sha, "status": "verified", "summary": first["prompt"], "version": n, "name": name},
                         "$push": {"versions": {"n": n, "sha": sha, "jobId": str(job["_id"]), "kind": job.get("kind", "new"),
                                                "prompt": job["prompt"][:300], "ts": ledger.now()}}}, upsert=True)
    ledger.set_job(db, job["_id"], status="done")
    return sha


# ---- the four calls ------------------------------------------------------------------------------------

def start(db, idea, user="demo", slug=None, fresh=False):
    """A new idea gets its own folder and lands on main when its gates pass. Naming the slug of an existing idea
    starts a change on a branch of it, which lands as its next version. With `fresh`, naming a slug designs that idea
    again from nothing, as its next version, in the same folder: no new idea and no new card."""
    if fresh and slug:
        job_id = ledger.create_job(db, slug, idea, user, fresh=True)
        job = _job(db, job_id)
        sha = gitops.ensure_branch(job["branch"], user, slug, idea, fresh=True)
        # clean means clean: the crew's earlier conversation about this idea is not resumed, and nothing modelled for
        # the last version is left in the work folder to hand in again
        db.claude_sessions.delete_many({"_id": f"{user}:{slug}"})
        work = body_folder()
        if work.is_dir():
            for old_file in work.iterdir():
                if old_file.is_file():
                    old_file.unlink()
        db.actions.insert_one({"jobId": job_id, "gateId": None, "kind": "commit", "label": "c0", "status": "verified",
                               "commitSha": sha, "attempt": 1, "planned": False, "ts": ledger.now()})
        ledger.set_job(db, job_id, status="running", runnerId=OWNER)
        return {"jobId": str(job_id), "slug": slug, "kind": job["kind"], "gates": [g["gateId"] for g in job["gates"]]}
    first = first_design(db, user, slug) if slug else None
    if first is not None:
        # a project with no version yet is not changed, it is carried on: same job, same choices, same passed stages
        if first["status"] in ("failed", "cancelled"):
            return carry_on(db, first["_id"], by="crew")
        return {"jobId": str(first["_id"]), "slug": slug, "kind": first["kind"], "carried_on": False,
                "note": "This project's first design is still open: work that job (forge_brief).",
                "gates": [g["gateId"] for g in first["gates"]]}
    if slug and db.jobs.find_one({"createdBy": user, "ideaSlug": slug}):
        evolve = True
    else:
        base = re.sub(r"[^a-z0-9]+", "-", idea.lower())[:32].strip("-") or "idea"
        slug, n = base, 2
        while db.jobs.find_one({"createdBy": user, "ideaSlug": slug}):
            slug, n = f"{base}-{n}", n + 1
        evolve = False
    job_id = ledger.create_job(db, slug, idea, user, evolve=evolve)
    job = _job(db, job_id)
    sha = gitops.ensure_branch(job["branch"], user, slug, idea)
    db.actions.insert_one({"jobId": job_id, "gateId": None, "kind": "commit", "label": "c0", "status": "verified",
                           "commitSha": sha, "attempt": 1, "planned": False, "ts": ledger.now()})
    ledger.set_job(db, job_id, status="running", runnerId=OWNER)
    return {"jobId": str(job_id), "slug": slug, "kind": "evolve" if evolve else "new",
            "gates": [g["gateId"] for g in job["gates"]]}


REVIEW_PENDING = ("Every design gate has passed. The finished gadget is now reviewed against the goal spec by a session that "
                  "did not design it. Say in one line that the review is next, and end your turn.")
REVIEW_WAKE = "Every design gate has passed. Review the finished gadget against the goal spec: call forge_brief."
SENT_BACK_WAKE = "The review sent the design back. Call forge_brief: it says what to fix, at which gate."


def brief(db, job_id, reviewer=True):
    """`reviewer` is False for the session that designed the gadget, when a separate one does the acceptance review."""
    job = _job(db, job_id)
    out = {"jobId": str(job["_id"]), "slug": job["ideaSlug"], "status": job["status"], "idea": _idea_text(job)}
    if job["status"] in ("done", "failed", "cancelled"):
        return {**out, "state": job["status"]}
    idx, gate, _ = _current(db, job)
    if gate is None:
        return {**out, "state": "ready_to_land"}
    if gate["check"] == "gate_acceptance" and not reviewer:
        return {**out, "state": "review_pending", "next": REVIEW_PENDING}
    if gate["check"] == "human":                          # a job planned when changes waited for a merge review
        ledger.record_gate(db, job["_id"], gate["gateId"], "human", 1, True, "retired", {}, "no merge review any more")
        return brief(db, job_id, reviewer)
    attempt = _attempt(db, job, gate)
    if attempt > MAX_ATTEMPTS:
        ledger.set_job(db, job["_id"], status="failed")
        return {**out, "state": "failed", "reason": f"{gate['gateId']} failed {MAX_ATTEMPTS} times"}
    ddir = gitops.design_dir(job["createdBy"], job["ideaSlug"])
    if gate["check"] != "gate_choices" and choices.offered(ddir) and not choices.picks(ddir):
        ledger.set_job(db, job["_id"], status="awaiting_choices")
        off = choices.offered(ddir)
        return {**out, "state": "awaiting_choices", "decisions": off["decisions"],
                "next": "The user chooses between these options; you cannot choose for them. In the viewer they pick on a "
                        "screen: say in one line that the choices are ready and end your turn. In the Claude app, show each "
                        "question with its options (name, line, cost) and end your turn; when the user answers, call "
                        "forge_choose with exactly the options they named, and nothing they did not name."}
    last_fail = db.actions.find_one({"jobId": job["_id"], "gateId": gate["gateId"], "kind": "gate", "passed": False},
                                    sort=[("ts", -1)])
    b = {**out, "state": "design", "gate": gate["gateId"], "role": gate["role"], "attempt": attempt, "max_attempts": MAX_ATTEMPTS,
         "crew": [gate["role"], *gate.get("with", [])],
         "role_instructions": _role_text(gate, ddir), "skills_given": _skill_names(gate, ddir),
         "previous_failure": (last_fail or {}).get("output"),
         "lessons": ledger.recent_lessons(db, job["createdBy"], gate["gateId"]),
         "submit_schema": SCHEMAS[gate["check"]].model_json_schema()}
    specf = ddir / "phase-1" / "goalspec.json"
    if specf.exists():
        b["goal_spec"] = json.loads(specf.read_text())
    from .gates_acceptance import must_account_for, sent_back
    back = sent_back(ddir).get(gate["gateId"]) if gate["check"] != "gate_acceptance" else None
    if back and db.actions.find_one({"jobId": job["_id"], "gateId": gate["gateId"], "kind": "gate", "reopened": True}):
        b["sent_back_by_the_review"] = {"findings": back,
                                        "rule": "The whole gadget was reviewed against the goal spec and this gate's work was "
                                                "found wrong. Fix exactly these and submit this gate again; keep everything "
                                                "that was not faulted."}
    from . import change
    co = change.for_brief(db, job, gate["gateId"])
    if co:
        b["change_order"] = co
    if gate["check"] == "gate_acceptance":
        def _read(rel):
            f = ddir / rel
            return json.loads(f.read_text()) if f.exists() else None
        body = _read("phase-6/body.json") or {}
        fw = _read("phase-5/firmware/checks.json") or {}
        b["task"] = ("You did not design this gadget. Judge the finished thing, whole, against the goal spec, as the person "
                     "who asked for it would. Judge every line in must_judge from the files, quote it exactly, and name the "
                     "file. Then look for what no single gate looks for: things that pass alone and fail together.")
        b["must_judge"] = must_account_for(b.get("goal_spec") or {})
        b["the_design"] = {
            "files": sorted(str(p.relative_to(ddir)) for p in ddir.rglob("*") if p.is_file() and ".git" not in p.parts),
            "parts_and_nets": _read("phase-5/design.json"),
            "parts_list": _read("phase-5/bom.json"),
            "wiring_checks": _read("phase-5/checks.json"),
            "firmware_checks": {k: fw.get(k) for k in ("checks", "not_checked", "screens")},
            "body": {k: body.get(k) for k in ("pieces", "openings", "breadboard_seat", "how_it_goes_together")},
            "body_checks": _read("phase-6/checks.json"),
            "layout": (_read("phase-5/connections.json") or {}).get("layout"),
            "calculations": (ddir / "phase-3" / "assumptions.md").read_text()[:3000] if (ddir / "phase-3" / "assumptions.md").exists() else None,
            "more": "forge_evidence(job_id, gate) gives a gate's files in full, the firmware source and the pictures"}
        b["rules_the_code_checks"] = [
            "every line of must_judge is in `checked`, quoted exactly, with met yes, no or cannot_tell",
            "every evidence names a file from the_design.files",
            "a blocking finding names the gate that owns the fault and says what was measured or read",
            "a requirement marked not met has a blocking finding",
            "the verdict is accept only when nothing blocks; a blocking finding reopens its gate and every gate after it"]
        return b
    if gate["check"] in ("gate_choices", "gate_goal_spec"):     # what the user attached is read where the idea is understood
        from . import brief as _brief
        ref = _brief.reference_for(db, job["createdBy"], job["ideaSlug"])
        if ref:
            b["reference_material"] = ref
    made = choices.chosen(ddir)
    if made:
        b["the_user_chose"] = {"choices": [{k: c[k] for k in ("id", "question", "name", "line", "sets", "said") if k in c} for c in made],
                               "rule": "These are the user's decisions. Design to them exactly. If one cannot be built, "
                                       "say which and why, and stop; never swap it for another option. Where a choice has "
                                       "'said', those are the user's own words about it: follow them within the option; if "
                                       "they cannot be met within it, say so to the user and do not guess."}
    if gate["check"] == "gate_choices":
        from .tray import bench_parts, printers
        _bid, bb_id = _bench_ids(db, job["createdBy"])
        cat = bench_parts()
        b["task"] = ("Before anything is designed, offer the user the few decisions that will shape this gadget most. Each "
                     "crew member offers at most the decisions that are truly theirs, as two to four options. The user's "
                     "idea is fixed: an option changes how the gadget is made, never what it is or does. Steve asks where "
                     "it will live; Tesla asks how it is powered; Archie and Linus ask only if a real choice exists for "
                     "this gadget. The user sees each option as a tile with its name, one line, what it adds to the cost "
                     "and what it does to the size. Mark the option you would pick as recommended.")
        b["the_users_bench"] = {"breadboard": {"partId": bb_id, "name": cat[bb_id]["name"], "size_mm": (cat[bb_id].get("mech") or {}).get("bbox")},
                                "other_breadboards": [{"partId": k, "name": p["name"], "size_mm": (p.get("mech") or {}).get("bbox"), "cost_cad": p.get("unitCost1")}
                                                      for k, p in cat.items() if p.get("category") == "breadboard" and k != bb_id
                                                      and (p.get("strips") or {}).get("power_rails")],
                                "note": "the finished product cannot be smaller than the breadboard inside it"}
        b["rules_the_code_checks"] = [
            f"2 to {choices.MAX_DECISIONS} decisions; 'place' (Steve's) and 'power' (Tesla's) are always among them",
            "every decision has 2 to 4 options with different names and exactly one recommended",
            "a question is at most 10 words, a name 4, a line 14",
            "every power option sets power (usb, battery or rechargeable); every place option sets place and seen_from (front, above or side)",
            "an option that changes the breadboard names a breadboard partId from the_users_bench",
            "a decision asked because of something the user wrote quotes those words in 'about', exactly as written"]
    elif gate["check"] == "gate_goal_spec":
        b["task"] = ("Write the goal spec: the ideal this gadget is judged against, before anything is designed. "
                     "State only what follows from the user's idea and ordinary expectations; every line must be "
                     "testable. Acceptance scenarios drive the firmware and the simulator later, and interfaces "
                     "say where a person meets the gadget.")
        b["thresholds"] = gate_defs()[gate["gateId"]]["thresholds"]
    elif gate["check"] == "gate_physics":
        b["task"] = ("Work out the numbers this gadget depends on. Write the calculation as a script whose output "
                     "the gate re-runs. The acceptance scenarios are already fixed in the goal spec.")
        b["thresholds"] = gate_defs()[gate["gateId"]]["thresholds"]
    elif gate["check"] == "gate_mechanical_bench":
        from . import cover
        from .tray import bench_parts, printers
        conn = json.loads((ddir / "phase-5" / "connections.json").read_text())
        settings = db.settings.find_one({"_id": job["createdBy"]}) or {}
        printer = printers().get(settings.get("printerId")) or printers()["generic-220"]
        prop = cover.propose(conn, bench_parts())
        b["task"] = ("Decide how the hinged cover exposes this gadget. The cover is generated by code on the bench "
                     "tray's hinge; you choose only the clearance and, for each user-facing part, whether it gets a "
                     "hole (reach it), a window (see it, oversized), or stays covered. Keep the standard proposal "
                     "unless the idea itself says otherwise, and say why in the rationale.")
        b["proposal"] = prop
        b["printer"] = {"name": printer["name"], "bed_mm": printer["bed_mm"]}
        b["tray"] = {"piece": f"tray-{conn['breadboard']['partId']}", "standard": "v1",
                     "note": "the tray and breadboard are reusable bench pieces; the cover is the printed piece for this idea"}
        b["rules_the_code_checks"] = [
            "every part marked must_expose keeps a usable opening (treatment hole, never none)",
            f"the ceiling clears the tallest obstacle ({prop['tallest']}) by at least the gate's minimum",
            "the cover fits the user's printer bed and the tray's hinge"]
        b["thresholds"] = gate_defs()[gate["gateId"]]["thresholds"]
    elif gate["check"] == "gate_body":
        from . import solidcraft
        from .gates_body import needs_opening
        design = json.loads((ddir / "phase-5" / "design.json").read_text())
        board, breadboard, cat = bench.load_board(design.get("boardId", "board-nano"), design.get("breadboardId", "bb-830"))
        printer = _user_printer(db, job["createdBy"])
        work = body_folder()
        kept = ddir / "phase-6" / "body.sc"
        if kept.exists() and not (work / "body.sc").exists():      # a later attempt starts from the design already handed in
            shutil.copyfile(kept, work / "body.sc")
        b["task"] = ("Design the printed body for this verified build and model it in Solidcraft with the solidcraft tools. "
                     "Start with skill_reference {\"skill\": \"solidcraft-modeling\"}. Work the sizes out as numbers first, "
                     "build in a few batch calls, and check volume and bounding box with measure as you go. Use screenshot "
                     "to look at what you made. Save the design as body.sc in the work folder and export one STL per "
                     "printed piece there (and a STEP beside it if you can), then call forge_submit.")
        b["work_folder"] = str(work)
        b["solidcraft"] = ("connected" if solidcraft.cli() else
                           "NOT INSTALLED on this computer: say so with forge_say and stop; do not submit a body")
        b["the_build"] = {
            "breadboard": {"name": breadboard["name"], "length_mm": breadboard["dims"]["l"], "width_mm": breadboard["dims"]["d"],
                           "thickness_mm": ((breadboard.get("mech") or {}).get("bbox") or [None, None, None])[2] or "not in the catalogue: leave room for 10"},
            "board": {"ref": "U1", "name": board["name"], "length_mm": board["dims"]["l"], "width_mm": board["dims"]["d"],
                      "sits": "plugged into the breadboard; its USB socket is at one short end and the cable must reach it"},
            "parts": [{"ref": p["ref"], "name": (cat.get(p["partId"]) or {}).get("name"),
                       "footprint_mm": (cat.get(p["partId"]) or {}).get("footprint_mm"),
                       "height_mm": (((cat.get(p["partId"]) or {}).get("mech") or {}).get("bbox") or [None, None, None])[2]
                                    or "not published: leave room and say what you assumed",
                       "a_person": ((cat.get(p["partId"]) or {}).get("interface") or {}).get("kind") or "does not meet it",
                       "note": (cat.get(p["partId"]) or {}).get("note")} for p in design.get("parts", [])],
            "wires": "jumper wires stand about 15 mm above the breadboard; a part on a cable can sit away from the breadboard"}
        b["needs_an_opening"] = needs_opening(design, cat)
        from .tray import bench_parts as _bp
        conn = bench.dimension(json.loads((ddir / "phase-5" / "connections.json").read_text()), _bp())
        b["product_frame"] = ("Model with z up from the surface the gadget stands on and -y towards the person using it (the "
                              "front). Every number you give is in this frame.")
        b["the_breadboard_frame"] = conn["frame"] + (". In breadboard_seat, usb_end is the direction its column-1 end points and "
                                                     "top_faces the direction its top faces. Looking at its top with the USB end on "
                                                     "your left, the row-a edge is the upper one.")
        b["where_things_are"] = {"breadboard_size_mm": conn["breadboard"]["size_mm"],
                                 "features": [{k: f[k] for k in ("ref", "what", "center_mm", "size_mm", "axes", "faces")} for f in conn["features"]],
                                 "modules": [{"ref": p["ref"], "outline_mm": p["outline_mm"], "reaches": p["extends"]} for p in conn["parts"] if p.get("outline_mm")],
                                 "position_unknown": [p["ref"] for p in conn["parts"] if p.get("position_unknown")],
                                 "on_leads": [{"ref": p["ref"], "name": p["name"], "size_mm": p.get("size_mm"),
                                               "leads_plug_in_at_mm": p["at_mm"][:2]} for p in conn["parts"] if p.get("cable") == "its own leads"],
                                 "on_leads_rule": "a part on its own leads (a battery pack, a holder) has no place on the breadboard: only its "
                                                  "leads plug in there. You choose where it sits in the body: give it a bay in `bays`, at "
                                                  "least its size, inside the body and empty. Code checks the bay and draws the part in it.",
                                 "note": "features are in the breadboard frame; code takes them through your seat into the product frame "
                                         "and checks each opening against them. A part with an unknown position gets an opening, unchecked."}
        from .gates_body import WRAP_MM, button_names, contents_box
        from . import skills as _sk
        facts_ = _sk.facts(ddir)
        names_ = button_names(design)
        b["layout"] = {
            "who_placed_the_parts": "Code, not Tesla. Tesla chose the parts and pins only. Code tried every way the "
                                    "breadboard can lie and every zone for each part a person meets, scored each for the "
                                    "hand and eye of the person described in `use`, and placed the best. Where a part sits, "
                                    "and which way the breadboard lies, are yours to decide: the options below are the "
                                    "search's best, with what is wrong with each.",
            "use": (conn.get("layout", {}).get("chosen") or {}).get("use"),
            "options": [{"seat": o["seat"], "moves": o["moves"], "score": o["score"], "what_is_wrong_with_it": o["why"] or ["nothing found"],
                         "controls": o["controls"]} for o in _layout_options(ddir, design, fixed=json.loads((ddir / "phase-5" / "layout.json").read_text()).get("wishes", {})
                                                                               if (ddir / "phase-5" / "layout.json").exists() else None)["options"]],
            "score": "lower is better; 0 is nothing wrong. The body gate scores your finished body the same way.",
            "parts": [{"ref": p["ref"], "name": p["name"], "half": p["half"], "column": p["col"],
                       **({"pressed_as": names_[p["ref"]]} if p["ref"] in names_ else {}),
                       **({"placed_for": p["placed_for"]} if p.get("placed_for") else {})} for p in conn["parts"]],
            "columns": conn["breadboard"]["columns"],
            "to_move_a_part": "Call forge_layout(job_id, {ref: {to: usb_end | middle | far_end, half: top | bottom}}) before "
                              "you model. Code places everything again, reruns the wiring checks and returns the new "
                              "where_things_are. It does not use up an attempt. A part whose pins straddle the centre gap "
                              "(a push button) has no half.",
            "first_decide": "how the person holds or faces it, which end each hand is at, and which way is up for them; "
                            "then the seat (which way the breadboard lies), then moves, then the shape."}
        if "handheld" in facts_ and not any(p.get("on_cable") for p in conn["parts"]):
            clo, chi = contents_box(conn)
            b["the_build_takes"] = {"low_corner_mm": [round(v, 1) for v in clo], "high_corner_mm": [round(v, 1) for v in chi],
                                    "in": "the breadboard frame, wires included",
                                    "rule": f"held in the hand, the body's outer size along each direction is at most the build's "
                                            f"size there plus {2 * WRAP_MM:.0f} mm"}
        from .gates_body import FRAME_MIN, GRID, OPEN_SIDES, SOLID_MAX, WALL_FIX, WALL_NAME
        wall = choices.setting(ddir, "wall") or "solid"
        b["walls"] = {"the_user_chose": WALL_NAME[wall], "what_to_make": WALL_FIX[wall],
                      "measured_as": "from each of the four sides and from above, the share of straight lines aimed at the build "
                                     "that reach it without meeting plastic. "
                                     + {"solid": f"Every side shows at most {SOLID_MAX:.0%}.",
                                        "grid": f"At least {OPEN_SIDES} sides show {GRID[0]:.0%} to {GRID[1]:.0%}; none shows more.",
                                        "frame": f"At least {OPEN_SIDES} sides show {FRAME_MIN:.0%} or more."}[wall]}
        seen = choices.setting(ddir, "seen_from")
        if seen:
            b["the_user_sees_it_from"] = {"front": "the front (-y): a display must face -y",
                                          "above": "above (+z): a display must face +z"}.get(seen, seen)
        spec = json.loads((ddir / "phase-1" / "goalspec.json").read_text()) if (ddir / "phase-1" / "goalspec.json").exists() else {}
        if spec.get("size_limit_mm"):
            b["size_limit_mm"] = spec["size_limit_mm"]
        from . import ergo, skills as _sk
        grip = ergo.use_model(spec, _sk.facts(ddir), [])["grip"]
        lines = ergo.eye_lines(grip, seen, [0, 0, 1], [1, 0, 0], [0, 1, 0])
        b["the_eyes_are"] = ({"direction_from_the_gadget": [round(float(x), 2) for x in lines[0][0]], "in_words": lines[0][1]}
                             if len(lines) == 1 else
                             {"in_words": f"square on to the screen, give or take {ergo.EYES['held_off_deg']:.0f} degrees any way"})
        b["the_eyes_are"]["rule"] = ("from there, a straight line to the centre and each corner of a screen's lit area must meet no "
                                     "plastic: size and place the window for that line of sight, not for square on")
        b["printer"] = {"name": printer["name"], "bed_mm": printer["bed_mm"], "nozzle_mm": printer.get("nozzle_mm"),
                        "fit_clearance_mm": printer.get("fit_clearance_mm")}
        b["rules_the_code_checks"] = [
            "body.sc and every piece's STL are in the work folder under the file names you submit",
            "every piece is a closed solid",
            "the saved design is rebuilt from its own features and must come to the same volume as the pieces you hand in",
            "every piece fits the printer bed",
            "the largest piece is at least the breadboard's length and width plus clearance, so the build goes in",
            "the body is a shell with room inside: plastic fills at most the share of its outer box given in thresholds",
            "every entry in needs_an_opening has an opening whose for_ref starts with that reference",
            "breadboard_seat is the breadboard's own size (length, width, thickness, within 3 mm), lies inside the body, "
            "and its two directions are at right angles with usb_end along its length",
            "from every feature in where_things_are, taken through your seat, nine straight lines out along the way it faces "
            "(its centre, edges and corners) must leave the body without touching plastic: cut the opening where the feature is",
            "the breadboard's space and every module's outline, taken through your seat, are empty in your model",
            "a display faces where the user sees it from",
            "a screen is seen whole from the_eyes_are: its centre and four corners, along that line of sight (on trial: "
            "reported, and blocking soon)",
            "a buzzer is heard, not seen: the wall stays over it, with a vent of small holes or slots in front of it that "
            "leaves at least half that wall (no opening is listed for it in needs_an_opening)",
            "a button or knob a person presses: its top is within 2 mm of the outer surface around its opening, or a printed "
            "piece named 'cap' rests on it and reaches that surface",
            "the finished size is within size_limit_mm, if the spec gives one",
            "every control is within reach of the digit that works it (layout.use), measured on your finished body from "
            "the base of that thumb; a control that cannot be reached without letting go fails",
            "controls are at least 10 mm apart centre to centre; a button pressed as 'up' is not below 'down', and "
            "'right' is not left of 'left', as the person sees them",
            "held in the hand: the body's outer size is at most the_build_takes plus 12 mm along each direction",
            "the walls are the kind the user chose (walls): how much of the build shows from outside is measured",
            "every part on its own leads (where_things_are.on_leads) has a bay in `bays`, at least its size, inside the body and empty"]
        b["the_code_cannot_check"] = ["whether each opening lines up with its part", "wall thickness and printing without supports",
                                      "whether the shape suits the use: the reviewer and the red team judge that from the picture"]
        b["thresholds"] = gate_defs()[gate["gateId"]]["thresholds"]
    elif gate["check"] == "gate_firmware_bench":
        design = json.loads((ddir / "phase-5" / "design.json").read_text())
        board, _bb, cat = bench.load_board(design.get("boardId", "board-nano"), design.get("breadboardId", "bb-830"))
        beh = ddir / "phase-3" / "behaviour.json"
        b["task"] = (f"Write the firmware for the verified circuit on the {board['name']}. The wiring is fixed: use exactly "
                     "the pins below, each in the mode given. Code compiles the sketch and runs every scenario on a "
                     "simulated microcontroller.")
        b["pins"] = design.get("pin_modes", [])
        b["nets"] = [{"name": n["name"], "pins": n["pins"], "purpose": n.get("purpose")} for n in design.get("nets", [])]
        b["parts"] = [{"ref": p["ref"], "partId": p["partId"], "name": (cat.get(p["partId"]) or {}).get("name"),
                       **({"value": p["value"]} if p.get("value") else {}),
                       **({"datasheet_constraints": cat[p["partId"]]["datasheet"]["key_constraints"]}
                          if ((cat.get(p["partId"]) or {}).get("datasheet") or {}).get("key_constraints") else {})}
                      for p in design.get("parts", [])]
        b["rules_the_code_checks"] = [
            "the sketch has setup() and loop() and refers to every pin in pins by its name or number; a din_pullup pin uses INPUT_PULLUP",
            "pins in i2c mode are driven through the Wire library, not named in the sketch",
            "the sketch compiles for the board",
            "a pressed button is simulated with 4 ms of contact bounce, and a held press must count once",
            "a scenario's press holds each named button (the din_pullup pin with that reads name) low for its milliseconds, "
            "with 4 ms of contact bounce at each edge, after the start-up time",
            "expect_sound 'beep' passes if the sound pin changes at least once during the scenario; 'silent' if it never does",
            "a pin that reads a sensor is set, before the sketch runs, to the volts the wiring gives for each scenario's reading: "
            "volts_at_0 at a reading of 0.0, volts_at_1 at 1.0, a straight line between (see pins)",
            "a display must be written to and show something, and scenarios that expect different things on it must not send it the same bytes",
            "each scenario's screen is saved as a picture for the reviewer; draw it so a person can tell the scenarios apart at a glance"]
        b["behaviour_to_implement"] = json.loads(beh.read_text()) if beh.exists() else []
    else:
        board_id, bb_id = _bench_ids(db, job["createdBy"], ddir)
        board, breadboard, cat = bench.load_board(board_id, bb_id)
        beh = ddir / "phase-3" / "behaviour.json"
        b["task"] = (f"Design the benchtop circuit on the user's {board['name']} (reference U1, {board['logic_v']} V logic, powered "
                     f"over USB) on a {breadboard['name']}. You decide parts, nets, pin modes and bring-up steps; code "
                     "places the parts, routes the jumper wires and checks the result.")
        b["board"] = {"name": board["name"], "power_pins": ["U1.5V", "U1.3V3", "U1.GND", "U1.VIN"], "limits": board["limits"],
                      "gpio": [{"pin": p["name"], "can": p["caps"], **({"bus": p["bus"]} if p.get("bus") else {}), **({"note": p.get("reserved") or p.get("note")} if p.get("reserved") or p.get("note") else {})}
                               for p in board["pins"] if "caps" in p]}
        b["bench_parts"] = [{"partId": p["partId"], "name": p["name"], "pins": [{x["name"]: x["role"]} for x in p["pins"]],
                             **({"electrical": {k: v for k, v in p["sim"].items() if k != "type"}} if {k for k in p.get("sim", {})} - {"type"} else {}),
                             **({"datasheet_constraints": p["datasheet"]["key_constraints"],
                                 "source": p["sources"][0]["vendor"]} if (p.get("datasheet") or {}).get("key_constraints") and p.get("sources") else {}),
                             **({"note": p["note"]} if p.get("note") else {})}
                            for p in cat.values() if p.get("v1Allowed") and "pins" in p and p["category"] != "dev_board"]
        from . import parts as _parts
        b["if_a_part_is_missing"] = ("Never substitute a weaker part and never stop for the user. Call forge_need_part with "
                                     "what the part is and what it must do, in numbers. A reading session finds a real "
                                     "part with a datasheet and adds it to bench_parts; then design with it.")
        asked = list(db.part_requests.find({"jobId": job["_id"]}).sort("ts", 1))
        if asked:
            b["part_requests"] = [{"what": r["what"], "status": r["status"], **({"partId": r["partId"]} if r.get("partId") else {}),
                                   **({"reason": r["reason"]} if r.get("reason") else {})} for r in asked]
        b["rules_the_code_checks"] = [
            "every part carries datasheet_constraints from its source of truth: read them before placing the part, and change the circuit when they demand it (the gate refuses unsourced parts)",
            "a module's supply pin is on a rail inside its supply range, its ground on GND, and each bus or signal pin on a board pin that can do that job (I2C data on the pin marked bus sda, clock on scl)",
            "every part pin is in exactly one net; there is a net containing U1.GND, and one containing U1.5V only if a part needs the supply directly",
            "every board GPIO pin in a net has a pin mode it supports; RX0 and TX1 are not used",
            "every LED is current-limited under its own max_mA (20 mA for 5 mm parts); no board pin carries more than 20 mA",
            "a resistor dissipates at most 80% of its rating (0.25 W for res-tht): heavy branches need res-power-5w",
            "a branch drawing hundreds of mA never runs from the board's 5 V rail: feed it from its own supply or battery and switch it with the MOSFET",
            "every battery or supply + lead runs through a ptc-fuse (hold >= 1.3x worst-case draw); 6 or 9 V packs feed VIN, never the 5 V pin",
            "when the spec states a lumen requirement, the lit emitters must reach it; if no bench part can, say which part the user must order instead of substituting a weaker one",
            "a button input uses din_pullup (button to GND) or has its own resistor to a rail; no input floats",
            "a pin that reads a sensor states volts_at_0 and volts_at_1 from the sensor's datasheet, both within the board's analogue range and at least 0.3 V apart",
            "the parts cost at most the budget the goal spec states; without one, the default in thresholds applies",
            "use only partIds from bench_parts; add no part the idea does not need"]
        b["behaviour_to_implement"] = json.loads(beh.read_text()) if beh.exists() else []
        b["thresholds"] = gate_defs()[gate["gateId"]]["thresholds"]
    return b


def submit(db, job_id, gate_id, design, lesson=None, reviewer=True):
    job = _job(db, job_id)
    if job["status"] in ("done", "failed", "cancelled"):
        return {"accepted": False, "reason": f"job is {job['status']}"}
    _on_branch(job)
    idx, gate, sysh = _current(db, job)
    if gate is not None and gate["check"] == "gate_acceptance" and not reviewer:
        return {"accepted": False, "reason": REVIEW_PENDING}
    if gate is None or gate["gateId"] != gate_id or gate["check"] == "human":
        return {"accepted": False, "reason": f"the gate that needs work now is {gate['gateId'] if gate else 'none'}, not {gate_id}; call forge_brief"}
    wait_dir = gitops.design_dir(job["createdBy"], job["ideaSlug"])
    if gate["check"] != "gate_choices" and choices.offered(wait_dir) and not choices.picks(wait_dir):
        return {"accepted": False, "reason": "the user has not chosen yet; nothing is designed before they do. End your turn."}
    attempt = _attempt(db, job, gate)
    if attempt > MAX_ATTEMPTS:
        ledger.set_job(db, job["_id"], status="failed")
        return {"accepted": False, "reason": f"{gate_id} already failed {MAX_ATTEMPTS} times"}
    if lesson and attempt > 1:                              # what the designer learned from the last failure
        write_learning(db, job["createdBy"], job["ideaSlug"], gate_id, lesson[:600], kind="lesson")
        db.actions.insert_one({"jobId": job["_id"], "gateId": gate_id, "kind": "plan", "label": "lesson learned",
                               "status": "verified", "attempt": attempt, "planned": False, "ts": ledger.now(), "result": lesson[:600]})
    exec_id = uuid.uuid4().hex[:8]
    ledger.begin_execution(db, job["_id"], gate_id, exec_id)
    ledger.set_gate_status(db, job["_id"], gate_id, "running")
    ddir = gitops.design_dir(job["createdBy"], job["ideaSlug"])

    def record(kind, label, **extra):
        ledger.record_sent(db, job["_id"], gate_id, kind, label, attempt, exec_id, **extra)

    try:
        model = SCHEMAS[gate["check"]].model_validate(design)
        writer = WRITE[gate["check"]]
        if writer is _write_physics:
            writer(model, ddir, record, job)
        else:
            writer(model, ddir, record, job, db)
        passed, output, paths = RUN[gate["check"]](ddir)
    except ValidationError as e:
        passed, paths = False, []
        output = "the submission does not match the schema: " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:6])
    except Exception as e:
        passed, output, paths = False, f"could not build the artefacts: {type(e).__name__}: {e}"[:600], []
    ledger.record_gate(db, job["_id"], gate_id, gate["check"], attempt, passed, hashes.input_hash(paths), sysh, output, exec_id)
    result = {"accepted": True, "gate": gate_id, "attempt": attempt, "passed": passed, "output": output}
    checks_file = ddir / {"gate_firmware_bench": "phase-5/firmware/checks.json", "gate_body": "phase-6/checks.json"}.get(gate["check"], "phase-5/checks.json")
    if gate["check"] in ("gate_electrical_bench", "gate_firmware_bench", "gate_body") and checks_file.exists():
        result["checks"] = json.loads(checks_file.read_text())["checks"]
    if not passed and gate["check"] == "gate_acceptance" and output.startswith("sent back"):
        # the review found a fault: the gate that owns it, and every design gate after it, is open again
        from .gates_acceptance import sent_back
        order = [g["gateId"] for g in job["gates"] if g["check"] not in ("gate_acceptance", "human", "gate_choices")]
        first = min((order.index(o) for o in sent_back(ddir) if o in order), default=None)
        if first is not None and attempt < MAX_ATTEMPTS:
            ledger.reopen(db, job["_id"], order[first:], output)
            gitops.commit(f"{job['ideaSlug']}: the review sent it back to {order[first]}", only=[ddir / "phase-7"])
            thread.wake(db, job["createdBy"], job["ideaSlug"], SENT_BACK_WAKE)
            return {**result, "state": "sent_back", "reopened": order[first:],
                    "next": "Your review is recorded and the design has gone back. End your turn."}
    if not passed:
        write_learning(db, job["createdBy"], job["ideaSlug"], gate_id, output)
        gitops.tidy(f"{job['ideaSlug']} {gate_id} attempt {attempt} failed")    # kept aside; the folder holds only what passed
        left = MAX_ATTEMPTS - attempt
        if left <= 0:
            ledger.set_job(db, job["_id"], status="failed")
            result["state"] = "failed"
        else:
            result.update({"state": "design", "attempts_left": left,
                           "next": "Fix the design and call forge_submit again for this gate. Pass `lesson`: one or two sentences "
                                   "on what was wrong and the rule you will follow, so later designs avoid it."})
        return result
    result["shadow_review"] = {
        "mode": "shadow (recorded, never blocking)",
        "instructions": "Before moving on, review this gate's output as a sceptical engineer who did not design it. "
                        "Call forge_evidence for the artefacts and renders, judge them against the goal spec and the "
                        "rubric, then call forge_review. Every blocking finding needs a measurable claim.",
        "rubric": RUBRIC.get(gate_id, [])}
    sha = gitops.commit(f"{job['ideaSlug']}: {gate_id} verified")
    ledger.record_commit(db, job["_id"], gate_id, sha)
    job = _job(db, job_id)
    nxt = brief(db, job_id)
    if nxt.get("gate") == "acceptance":             # the designers stop here; a fresh session reviews
        thread.wake(db, job["createdBy"], job["ideaSlug"], REVIEW_WAKE)
        result.update({"state": "review_pending", "next_gate": "acceptance", "next": REVIEW_PENDING})
        return result
    if nxt["state"] == "ready_to_land":
        note = {"version": "new version on main", "evolve": "change landed on main as the next version"}.get(job.get("kind"), "new idea created on main")
        result.update({"state": "done", "commit": _land(db, job, note)})
    else:
        result.update({"state": nxt["state"], "next_gate": nxt.get("gate"), "next": nxt.get("next") or "Call forge_brief for the next gate."})
    return result



def cancel(db, job_id):
    job = _job(db, job_id)
    if job["status"] in ("done", "cancelled"):
        return {"cancelled": False, "reason": f"job is {job['status']}"}
    ledger.set_job(db, job["_id"], status="cancelled")
    return {"cancelled": True}


def offered_choices(db, job_id):
    """What the user is asked to choose, their picks if made, and the idea the choices cannot change."""
    job = _job(db, job_id)
    ddir = gitops.design_dir(job["createdBy"], job["ideaSlug"])
    off, got = choices.offered(ddir), choices.picks(ddir)
    if off is None:                     # another job's branch is checked out: read what this job committed
        import subprocess
        def show(rel):
            r = subprocess.run(["git", "show", f"{job['branch']}:ideas/{job['createdBy']}/{job['ideaSlug']}/{rel}"],
                               cwd=gitops.repo(), capture_output=True, text=True)
            return json.loads(r.stdout) if r.returncode == 0 else None
        off, got = show("phase-0/choices.json"), show("phase-0/picks.json")
    return {"jobId": str(job["_id"]), "idea": _idea_text(job), "status": job["status"], "decisions": (off or {}).get("decisions", []),
            "picks": (got or {}).get("picks"), "recommended": choices.recommended(off) if off else {}}


def choose(db, job_id, picked, by="user", defaulted=(), said=None):
    _on_branch(_job(db, job_id))
    """The user's picks. Recorded once, committed, and the forge is woken to carry on with them. Only a job waiting
    for choices, after the offer passed its gate, takes them."""
    from . import thread
    job = _job(db, job_id)
    if job["status"] != "awaiting_choices":
        return {"chosen": False, "reason": f"this job is not waiting for choices (it is {job['status']})"}
    ddir = gitops.design_dir(job["createdBy"], job["ideaSlug"])
    try:
        choices.choose(ddir, picked, by, defaulted, said)
    except ValueError as e:
        return {"chosen": False, "reason": str(e)}
    gitops.commit(f"{job['ideaSlug']}: the user's design choices", only=[ddir / "phase-0"])
    ledger.set_job(db, job["_id"], status="running")
    made = choices.chosen(ddir)
    db.actions.insert_one({"jobId": job["_id"], "gateId": "design_choices", "kind": "plan", "label": "the user chose", "status": "verified",
                           "attempt": 1, "planned": False, "ts": ledger.now(), "result": "; ".join(f"{c['question']} {c['name']}" for c in made)[:600]})
    thread.wake(db, job["createdBy"], job["ideaSlug"],
               "[From Gadget Forge, not the user] The user has chosen: "
               + "; ".join(f"{c['question']} -> {c['name']}" + (f" (in their words: {c['said']})" if c.get("said") else "") for c in made)
               + ". Call forge_brief and carry on with the design, to these choices exactly.")
    return {"chosen": True, "choices": made}


def status(db, job_id):
    job = _job(db, job_id)
    gates = []
    for g in job["gates"]:
        tries = list(db.actions.find({"jobId": job["_id"], "gateId": g["gateId"], "kind": "gate",
                                      "status": {"$in": ["verified", "failed"]}}).sort("ts", 1))
        gates.append({"gate": g["gateId"], "status": g.get("status", "pending"), "attempts": len(tries),
                      "last_output": tries[-1].get("output") if tries else None})
    from . import views
    st = views.job_state(db, job)
    return {"jobId": str(job["_id"]), "slug": job["ideaSlug"], "kind": job["kind"], "status": job["status"],
            "state": st["label"], "stale": st["stale"], "stalled": st["stalled"], "idea": job["prompt"], "gates": gates}


class Finding(BaseModel):
    severity: str = Field(description="blocking or advisory (shadow mode records both; neither stops the job yet)")
    category: str = Field(description="function, usability, assembly, manufacture, spec_gap or other")
    claim: str = Field(description="a measurable statement, e.g. 'D1 draws 31 mA through R1', never a feeling")
    evidence: str = Field(description="which artefact or render shows it, e.g. 'phase-5/wiring.md' or 'checks.json LED current'")
    proposed_check: Optional[str] = Field(None, description="the deterministic check that would catch this in code next time")


def review(db, job_id, gate_id, verdict, findings, notes=None):
    """Record the shadow reviewer's verdict against a passed gate. Never blocks; always remembered."""
    job = _job(db, job_id)
    gate = next((g for g in job["gates"] if g["gateId"] == gate_id), None)
    if gate is None or gate.get("status") != "verified":
        return {"recorded": False, "reason": f"{gate_id} is not a verified gate on this job"}
    if verdict not in ("accept", "concerns"):
        return {"recorded": False, "reason": "verdict must be accept or concerns"}
    try:
        fs = [Finding.model_validate(f).model_dump() for f in (findings or [])]
    except ValidationError as e:
        return {"recorded": False, "reason": "findings do not match the schema: " + "; ".join(
            f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5])}
    if verdict == "concerns" and not fs:
        return {"recorded": False, "reason": "a concerns verdict needs at least one finding"}
    doc = {"jobId": job["_id"], "gateId": gate_id, "mode": "shadow", "verdict": verdict,
           "findings": fs, "notes": (notes or "")[:600], "ts": ledger.now()}
    db.reviews.insert_one(doc)
    db.actions.insert_one({"jobId": job["_id"], "gateId": gate_id, "kind": "review",
                           "label": f"shadow review: {verdict}", "status": "verified", "attempt": 1, "planned": False,
                           "ts": ledger.now(),
                           "result": "; ".join(f"[{f['severity']}] {f['claim']}" for f in fs)[:400] or "no findings"})
    blocking = sum(1 for f in fs if f["severity"] == "blocking")
    return {"recorded": True, "verdict": verdict, "findings": len(fs), "blocking": blocking,
            "note": "shadow mode: nothing is blocked; the findings are in the ledger and will calibrate the "
                    "blocking reviewer later"}


def evidence(db, job_id, gate_id):
    """The artefacts the reviewer judges: texts inline, render file paths listed."""
    job = _job(db, job_id)
    ddir = gitops.design_dir(job["createdBy"], job["ideaSlug"])

    def txt(rel, limit=6000):
        f = ddir / rel
        return f.read_text()[:limit] if f.exists() else None

    out = {"jobId": str(job["_id"]), "gate": gate_id, "goal_spec": txt("phase-1/goalspec.json"), "renders": []}
    if gate_id == "design_choices":
        out["idea"] = _idea_text(job)
        out["choices"] = txt("phase-0/choices.json")
    elif gate_id == "goal_spec":
        out["idea"] = _idea_text(job)
    elif gate_id == "physics_calcs":
        out["calcs_py"] = txt("phase-3/calcs.py")
        out["assumptions_md"] = txt("phase-3/assumptions.md")
        out["behaviour"] = txt("phase-3/behaviour.json")
    elif gate_id == "electrical_bench":
        out["design"] = txt("phase-5/design.json")
        out["checks"] = txt("phase-5/checks.json")
        out["wiring_md"] = txt("phase-5/wiring.md")
    elif gate_id == "firmware_bench":
        out["design"] = txt("phase-5/design.json")
        out["behaviour"] = txt("phase-3/behaviour.json")
        out["firmware"] = txt("phase-5/firmware/firmware.ino")
        out["checks"] = txt("phase-5/firmware/checks.json")
        out["renders"] = sorted(str(f) for f in (ddir / "phase-5" / "firmware" / "screens").glob("*.png"))
    elif gate_id == "body_bench":
        out["body"] = txt("phase-6/body.json")
        out["checks"] = txt("phase-6/checks.json")
        out["renders"] = [str(ddir / "phase-6" / "body.png")] if (ddir / "phase-6" / "body.png").exists() else []
    elif gate_id == "mechanical_bench":
        out["cover"] = txt("phase-6/cover.json")
        out["print_md"] = txt("phase-6/print.md")
        out["renders"] = sorted(str(f) for f in (ddir / "phase-6" / "renders").glob("*.png")) if (ddir / "phase-6" / "renders").exists() else []
    gate_row = db.actions.find_one({"jobId": job["_id"], "gateId": gate_id, "kind": "gate", "passed": True}, sort=[("ts", -1)])
    out["gate_output"] = (gate_row or {}).get("output")
    return out


def land_waiting(db):
    """Changes left waiting for the retired merge review land as their idea's next version."""
    landed = []
    for job in db.jobs.find({"status": {"$in": ["awaiting_merge", "merge_approved", "merging"]}}):
        idx, gate, _ = _current(db, job)
        if gate is not None and gate["check"] != "human":
            continue
        for g in job["gates"]:
            if g["check"] == "human" and g["status"] != "verified":
                ledger.record_gate(db, job["_id"], g["gateId"], "human", 1, True, "retired", {}, "no merge review any more")
        try:
            landed.append(_land(db, _job(db, job["_id"]), "change landed on main as the next version"))
        except Exception as e:                            # a branch that no longer merges stays as it was, and says why
            db.actions.insert_one({"jobId": job["_id"], "gateId": None, "kind": "commit", "label": f"could not land: {e}"[:300],
                                   "status": "failed", "attempt": 1, "planned": False, "ts": ledger.now()})
    return landed


def recheck(db, user, slug):
    """Run every stage's check again on the idea's landed design, in a copy: the design itself is not touched.
    This is how a check on trial is proven before it blocks: it must pass what already landed, or what it finds
    there must be a real fault."""
    import subprocess
    import tempfile
    idea = db.ideas.find_one({"userId": user, "slug": slug}) or {}
    if not idea.get("mainSha"):
        return {"ok": False, "reason": "this idea has no landed version to check"}
    rel = f"ideas/{user}/{slug}"
    with tempfile.TemporaryDirectory() as tmp:
        tar = subprocess.run(["git", "-C", str(gitops.repo()), "archive", idea["mainSha"], rel], capture_output=True)
        if tar.returncode:
            return {"ok": False, "reason": tar.stderr.decode()[:300]}
        subprocess.run(["tar", "-x", "-C", tmp], input=tar.stdout, check=True)
        ddir = Path(tmp) / rel
        gates_, _ = plan_gates()
        out = []
        for g in gates_:
            if g["check"] in ("human", "gate_choices", "gate_acceptance"):
                continue
            try:
                passed, output, _ = RUN[g["check"]](ddir)
            except Exception as e:
                passed, output = False, f"{type(e).__name__}: {e}"
            out.append({"gate": g["gateId"], "passed": passed, "output": output[:600]})
        found = []
        for f in (ddir / "phase-5" / "checks.json", ddir / "phase-5" / "firmware" / "checks.json", ddir / "phase-6" / "checks.json"):
            if f.exists():
                found += [{"where": str(f.relative_to(ddir)), **c} for c in json.loads(f.read_text()).get("checks", [])
                          if not c["ok"] or c.get("advisory")]
    return {"ok": True, "slug": slug, "version": idea.get("version"), "gates": out, "failing_or_on_trial": found}
