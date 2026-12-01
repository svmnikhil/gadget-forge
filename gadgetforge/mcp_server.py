"""Gadget Forge as a local MCP server for the Claude desktop app: python -m gadgetforge.mcp_server

Claude does the design thinking; these tools do the placing, checking, recording and committing.
The viewer (http://localhost:7610 by default, GF_PORT to change) is started alongside so every result can be looked at.
Nothing here calls a model, so no API key is needed.
"""
import contextlib
import json
import os
import socket
import sys
from pathlib import Path

import forge

forge.require_config()

from mcp.server.fastmcp import FastMCP  # noqa: E402

from forge import change, session, thread, toolchain, tray, views  # noqa: E402

PORT = int(os.environ.get("GF_PORT", os.environ.get("PORT", "7610")))
USER = os.environ.get("GF_USER", "demo")
_db = None
mcp = FastMCP("gadgetforge")


def db():
    global _db
    if _db is None:
        _db = forge.connect()
    return _db


def _quiet(fn, *a, **k):
    """stdout belongs to the MCP protocol: anything the code prints goes to stderr instead."""
    with contextlib.redirect_stdout(sys.stderr):
        return fn(*a, **k)


def _view(slug=None):
    return f"http://localhost:{PORT}/" + (f"#/idea/{slug}" if slug else "")


# The acceptance review is done by a session that did not design the gadget. The viewer's runner starts one for it
# (GF_REVIEW=1); the session that designed is told to stop. In the Claude app there is one session, and it reviews.
REVIEWER = os.environ.get("GF_SOURCE", "desktop") != "headless" or os.environ.get("GF_REVIEW") == "1"
SOURCE = os.environ.get("GF_SOURCE", "desktop")      # desktop (the plugin) or headless (launched by the viewer)
RUN_ID = os.environ.get("GF_RUN_ID")


def _port_open():
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def _older_viewer_quit():
    """A viewer from another installed version is on the port: ask it to step aside (it refuses while a crew works,
    and then keeps serving until the next start). True when the port is free for this version."""
    import time
    import urllib.request
    from forge import paths
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/app/version", timeout=3) as r:
            there = json.loads(r.read())
    except Exception:
        return False                                # not a viewer we can talk to: leave it alone
    if there.get("version") == paths.version() or there.get("busy"):
        return False
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/app/quit", method="POST", data=b"")
        with urllib.request.urlopen(req, timeout=3) as r:
            if not json.loads(r.read()).get("quitting"):
                return False
    except Exception:
        return False
    for _ in range(40):
        time.sleep(0.25)
        if not _port_open():
            return True
    return False


def start_viewer():
    """The viewer runs as its own process so it, and the conversations it runs, outlive the Claude desktop app."""
    if _port_open():
        if not _older_viewer_quit():
            return                                  # already running (another session, or python -m gadgetforge)
    import subprocess
    from forge import paths
    root = paths.CODE
    paths.data().mkdir(parents=True, exist_ok=True)
    log = open(paths.data() / "viewer.log", "ab")
    subprocess.Popen([sys.executable, "-m", "gadgetforge"], cwd=str(root), stdin=subprocess.DEVNULL, stdout=log,
                     stderr=log, env={**os.environ, "GF_NO_BROWSER": "1", "GF_PORT": str(PORT)},
                     start_new_session=True)


@mcp.tool()
def forge_bench() -> dict:
    """The user's bench: which dev board, breadboard and 3D printer they have and the choices available.
    Call this first; if nothing is chosen yet, ask the user and call
    forge_set_bench before designing."""
    saved = db().settings.find_one({"_id": USER}) or {}
    parts, printers = tray.bench_parts(), tray.printers()
    return {"chosen": {k: saved.get(k) for k in ("boardId", "breadboardId", "printerId")},
            "boards": [{"id": p["partId"], "name": p["name"]} for p in parts.values() if p["category"] == "dev_board"],
            "breadboards": [{"id": p["partId"], "name": p["name"]} for p in parts.values() if p["category"] == "breadboard"],
            "printers": [{"id": p["printerId"], "name": p["name"], "bed_mm": p["bed_mm"]} for p in printers.values()],
            "toolchain": toolchain.report(),
            "bench_page": f"http://localhost:{PORT}/bench.html"}


@mcp.tool()
def forge_set_bench(board_id: str, breadboard_id: str, printer_id: str = "generic-220") -> dict:
    """Save the user's dev board, breadboard and 3D printer (ids from forge_bench)."""
    parts = tray.bench_parts()
    if board_id not in parts or breadboard_id not in parts or printer_id not in tray.printers():
        return {"saved": False, "reason": "unknown id; use ids from forge_bench"}
    db().settings.update_one({"_id": USER}, {"$set": {"boardId": board_id, "breadboardId": breadboard_id, "printerId": printer_id}}, upsert=True)
    return {"saved": True}


@mcp.tool()
def forge_ideas() -> list:
    """The user's ideas: what is on main (and whether it went stale) and any change waiting for them, with the
    same labels the viewer shows. Use a slug with forge_start to change an existing idea."""
    return [{**e, "view": _view(e["slug"])} for e in views.overview(db(), USER)]


@mcp.tool()
def forge_start(idea: str, slug: str = "") -> dict:
    """Start forging. `idea` is the user's request in their own words. Leave `slug` empty for a new idea; pass an
    existing idea's slug to make a change to it (that runs on a branch and ends in a merge review by the user).
    A project with no version yet is never changed: passing its slug carries on its first design where it stopped,
    with the user's choices and every passed stage kept and a fresh set of tries for the stage it stopped at.
    Returns the job id and the gates in order. Then call forge_brief."""
    r = _quiet(session.start, db(), idea, USER, slug or None)
    return {**r, "view": _view(r["slug"]), "next": "Call forge_brief with this jobId."}


def _with_inbox(r, job_id):
    """In a session the viewer started, hand over what the user typed since the session began. It rides on the
    tools the crew calls at every gate, so a message reaches a running forge within one gate."""
    if not RUN_ID or not isinstance(r, dict):
        return r
    try:
        slug = session._job(db(), job_id)["ideaSlug"]
    except Exception:
        return r
    said = thread.take_for_run(db(), USER, slug, RUN_ID)
    if said:
        r["the_user_just_said"] = {"messages": said, "rule": "The user wrote this while you worked. Read it first, say in one "
                                   "forge_say line what you will do about it, and follow it. It outranks your plan, never the gates."}
    return r


@mcp.tool()
def forge_brief(job_id: str) -> dict:
    """What the current gate needs: the role to play and its instructions, the task, reference data (board pins,
    bench parts, limits, behaviour to implement), the JSON schema to fill in, the previous failure and lessons
    from earlier failures. Read all of it before designing."""
    return _with_inbox(_quiet(session.brief, db(), job_id, REVIEWER), job_id)


@mcp.tool()
def forge_submit(job_id: str, gate: str, design: dict, lesson: str = "") -> dict:
    """Submit your design for the current gate, as an object matching submit_schema from forge_brief. Code writes
    the files, places and wires the parts, runs the gate's checks, records everything in the ledger and commits
    on a pass. Returns passed, the gate's output and each check. On a failure, fix the design and submit again,
    passing `lesson` (what was wrong and the rule you will follow). Never tell the user a gate passed unless
    this returned passed: true."""
    r = _quiet(session.submit, db(), job_id, gate, design, lesson or None, REVIEWER)
    r["view"] = _view(session.status(db(), job_id)["slug"])
    return _with_inbox(r, job_id)


@mcp.tool()
def forge_choose(job_id: str, picks: dict) -> dict:
    """Record the user's design choices: {decision id: option id} for every decision offered. Call it only with
    what the user themselves picked, after showing them the options from forge_brief. Never choose for them."""
    return _quiet(session.choose, db(), job_id, picks, "user, through Claude")


@mcp.tool()
def forge_layout(job_id: str, moves: dict) -> dict:
    """Archie's, at the body gate: move parts along the breadboard so the body can be shaped around the person using
    it. `moves` is {ref: {"to": "usb_end" | "middle" | "far_end", "half": "top" | "bottom"}}; give either key or both.
    Code places every part again with no two bodies touching and reruns all wiring checks; pins, nets and firmware
    stay as they are. Returns the new where_things_are, or the reason nothing changed."""
    return _quiet(session.layout, db(), job_id, moves)


@mcp.tool()
def forge_need_part(job_id: str, what: str, must: list[str]) -> dict:
    """The design needs a part that is not in bench_parts. Say `what` it is in plain words and list what it `must`
    do, with numbers where they matter (supply voltage, size, range, resolution). Never substitute a weaker part
    instead. A separate reading session finds a real part with a datasheet and adds it to the catalogue."""
    from forge import parts
    st = session.status(db(), job_id)
    r = parts.need(db(), USER, st["slug"], job_id, what, must)
    if not r["ok"]:
        return r
    if SOURCE == "headless":
        r["next"] = ("Tell the user with forge_say which part is being found, then end your turn. You are resumed when "
                     "it is in the catalogue; call forge_brief again then.")
    else:
        r["next"] = ("Parts are found by the Gadget Forge viewer's runner. Tell the user the part is being looked for and "
                     "that the forge continues from the viewer once it is found.")
    return r


@mcp.tool()
def forge_add_part(request_id: str, record: dict) -> dict:
    """For the part-reading session only. Hand in one part record for one request: name, category, does, vendor
    {name, country, url}, price_cad, supply {v_min, v_max, typ_ma, max_ma} or null, pins [{name, function}] in
    header order, pitch_mm, adapter {name, url, price_cad} or null, size_mm [l, w, h] (h null if unpublished),
    datasheet_url, constraints {limit: value with units}, interface.
    Code checks it; on a refusal, fix what `problems` names and call again."""
    from forge import parts
    return parts.add(db(), request_id, record, tray.bench_parts())


@mcp.tool()
def forge_part_not_found(request_id: str, reason: str) -> dict:
    """For the part-reading session only: no real part meets the request. One sentence saying why."""
    from forge import parts
    return parts.give_up(db(), request_id, reason)


@mcp.tool()
def forge_evidence(job_id: str, gate: str) -> list:
    """The evidence pack for reviewing a passed gate: the goal spec, the gate's artefacts and output as
    text, and the renders as images. Use it before forge_review."""
    from mcp.server.fastmcp import Image
    out = _quiet(session.evidence, db(), job_id, gate)
    renders = out.pop("renders", [])
    parts = [json.dumps(out, indent=1)]
    for f in renders[:6]:
        try:
            parts.append(Image(path=f))
        except Exception:
            parts.append(f"render unavailable: {f}")
    return parts


@mcp.tool()
def forge_review(job_id: str, gate: str, verdict: str, findings: list[dict] = [], notes: str = "") -> dict:
    """Record your shadow review of a passed gate. verdict: accept | concerns. Each finding:
    {severity: blocking|advisory, category, claim (measurable), evidence (artefact or render),
    proposed_check (optional)}. Shadow mode: nothing is blocked, everything is remembered."""
    return _quiet(session.review, db(), job_id, gate, verdict, findings, notes or None)


@mcp.tool()
def forge_status(job_id: str) -> dict:
    """Where a job stands: each gate, its attempts and its last output."""
    r = session.status(db(), job_id)
    return _with_inbox({**r, "view": _view(r["slug"]), "ledger": f"http://localhost:{PORT}/ledger.html?job={job_id}"}, job_id)


@mcp.tool()
def forge_summary(job_id: str) -> dict:
    """The change summary the viewer shows above Merge: what changed, what is proven, what is not, stale gates
    and blocking review findings. Show it to the user before asking whether to merge."""
    return views.summary(db(), session._job(db(), job_id))


@mcp.tool()
def forge_merge(job_id: str) -> dict:
    """Merge a verified change into the idea on main. Only after the user has seen forge_summary and said yes,
    here or with the Merge button in the viewer. Refused when a gate is stale."""
    return _quiet(session.merge, db(), job_id)


@mcp.tool()
def forge_thread(slug: str) -> list:
    """The idea's conversation, shared with the Gadget Forge viewer: what the user typed there and what Claude
    said from the viewer or the desktop app. Read it before acting on an idea."""
    return [{"id": str(m["_id"]), "source": m["source"], "role": m["role"], "text": m["text"], "ts": m["ts"].isoformat()}
            for m in thread.messages(db(), USER, slug)][-60:]


@mcp.tool()
def forge_say(slug: str, text: str, job_id: str = "", progress: bool = False) -> dict:
    """Post a message to the idea's conversation in the viewer (results, review findings, answers).
    The user reads the viewer, so report there as well as here. Pass progress=True for a step on the way (a stage
    started or passed, what you are doing now): the viewer folds those into a quiet trail under the request, and
    shows your last message of the turn in full."""
    mid = thread.say(db(), USER, slug or thread.NEW_IDEA, text, SOURCE, job_id=job_id or None, run_id=RUN_ID,
                     kind="progress" if progress else "text")
    return {"posted": True, "id": str(mid), "view": _view(slug or None)}


@mcp.tool()
def forge_ask(slug: str, question: str, options: list[str], job_id: str = "") -> dict:
    """Ask the person something only they can decide, with 2 to 4 short answers they can tap (each at most 6 words).
    They can still type their own. Use it instead of a question in forge_say whenever the answers can be listed,
    then end your turn: their answer resumes you."""
    opts = [str(o).strip() for o in options if str(o).strip()]
    if not 2 <= len(opts) <= 4 or any(len(o.split()) > 6 for o in opts):
        return {"asked": False, "reason": "give 2 to 4 answers, each at most 6 words"}
    mid = thread.say(db(), USER, slug, question, SOURCE, job_id=job_id or None, run_id=RUN_ID, kind="ask")
    db().messages.update_one({"_id": mid}, {"$set": {"options": opts}})
    return {"asked": True, "next": "End your turn; the person's answer resumes you."}


@mcp.tool()
def forge_triage(slug: str, message_id: str = "") -> dict:
    """When the person asks for something the stage at work does not do (another option for a choice they made, a
    change to what the gadget must do, or a stage that passed done again or differently), never refuse it: call
    this. You become Steve, their product owner, and read the request. Pass the message id from forge_thread, or
    leave it empty for their latest message. Then call forge_propose_change."""
    return _quiet(change.triage_brief, db(), USER, slug, message_id or None)


@mcp.tool()
def forge_propose_change(slug: str, order: dict, message_id: str = "") -> dict:
    """Steve's change order, matching the triage brief's submit_schema. Code checks it, works out which stages run
    again and who does them, and shows the person; nothing changes until they accept. Then end your turn."""
    return _quiet(change.propose, db(), USER, slug, order, message_id or None, SOURCE)


@mcp.tool()
def forge_answer_change(change_id: str, accept: bool) -> dict:
    """The person's answer to a proposed change, only after you showed them the change and what it reruns and they
    said yes or no themselves. Accepting makes the change; the crew is woken to do it."""
    return _quiet(change.accept if accept else change.decline, db(), change_id, "the person, through Claude")


@mcp.tool()
def forge_cancel(job_id: str) -> dict:
    """Cancel a job the user no longer wants."""
    return session.cancel(db(), job_id)


def main():
    _quiet(db)        # local server up and schema current before the first tool call or page load
    start_viewer()
    mcp.run()


if __name__ == "__main__":
    main()
