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
import threading

import forge

forge.require_config()

from mcp.server.fastmcp import FastMCP  # noqa: E402

from forge import session, tray  # noqa: E402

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


def start_viewer():
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", PORT)) == 0:
            return                                  # already running (another session, or python -m gadgetforge)
    import uvicorn
    cfg = uvicorn.Config("api.app:app", host="127.0.0.1", port=PORT, log_level="warning", log_config=None)
    threading.Thread(target=uvicorn.Server(cfg).run, daemon=True).start()


@mcp.tool()
def forge_bench() -> dict:
    """The user's bench: which dev board, breadboard and 3D printer they have, the choices available, and the
    tray pieces suggested for printing. Call this first; if nothing is chosen yet, ask the user and call
    forge_set_bench before designing."""
    saved = db().settings.find_one({"_id": USER}) or {}
    parts, printers = tray.bench_parts(), tray.printers()
    return {"chosen": {k: saved.get(k) for k in ("boardId", "breadboardId", "printerId")},
            "boards": [{"id": p["partId"], "name": p["name"]} for p in parts.values() if p["category"] == "dev_board"],
            "breadboards": [{"id": p["partId"], "name": p["name"]} for p in parts.values() if p["category"] == "breadboard"],
            "printers": [{"id": p["printerId"], "name": p["name"], "bed_mm": p["bed_mm"]} for p in printers.values()],
            "tray_pieces_to_print": tray.suggest(saved.get("boardId"), saved.get("breadboardId")) if saved.get("breadboardId") else None,
            "bench_page": f"http://localhost:{PORT}/bench.html"}


@mcp.tool()
def forge_set_bench(board_id: str, breadboard_id: str, printer_id: str = "generic-220") -> dict:
    """Save the user's dev board, breadboard and 3D printer (ids from forge_bench)."""
    parts = tray.bench_parts()
    if board_id not in parts or breadboard_id not in parts or printer_id not in tray.printers():
        return {"saved": False, "reason": "unknown id; use ids from forge_bench"}
    db().settings.update_one({"_id": USER}, {"$set": {"boardId": board_id, "breadboardId": breadboard_id, "printerId": printer_id}}, upsert=True)
    return {"saved": True, "tray_pieces_to_print": tray.suggest(board_id, breadboard_id)}


@mcp.tool()
def forge_ideas() -> list:
    """The user's existing ideas (slug, title, status). Use a slug with forge_start to change an existing idea."""
    out = []
    for i in db().ideas.find({"userId": USER}):
        out.append({"slug": i["slug"], "title": i.get("summary"), "status": i.get("status"), "view": _view(i["slug"])})
    return out


@mcp.tool()
def forge_start(idea: str, slug: str = "") -> dict:
    """Start forging. `idea` is the user's request in their own words. Leave `slug` empty for a new idea; pass an
    existing idea's slug to make a change to it (that runs on a branch and ends in a merge review by the user).
    Returns the job id and the gates in order. Then call forge_brief."""
    r = _quiet(session.start, db(), idea, USER, slug or None)
    return {**r, "view": _view(r["slug"]), "next": "Call forge_brief with this jobId."}


@mcp.tool()
def forge_brief(job_id: str) -> dict:
    """What the current gate needs: the role to play and its instructions, the task, reference data (board pins,
    bench parts, limits, behaviour to implement), the JSON schema to fill in, the previous failure and lessons
    from earlier failures. Read all of it before designing."""
    return _quiet(session.brief, db(), job_id)


@mcp.tool()
def forge_submit(job_id: str, gate: str, design: dict, lesson: str = "") -> dict:
    """Submit your design for the current gate, as an object matching submit_schema from forge_brief. Code writes
    the files, places and wires the parts, runs the gate's checks, records everything in the ledger and commits
    on a pass. Returns passed, the gate's output and each check. On a failure, fix the design and submit again,
    passing `lesson` (what was wrong and the rule you will follow). Never tell the user a gate passed unless
    this returned passed: true."""
    r = _quiet(session.submit, db(), job_id, gate, design, lesson or None)
    r["view"] = _view(session.status(db(), job_id)["slug"])
    return r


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
    return {**r, "view": _view(r["slug"]), "ledger": f"http://localhost:{PORT}/ledger.html?job={job_id}"}


@mcp.tool()
def forge_merge(job_id: str) -> dict:
    """Merge a verified change into the idea on main. Only call this after the user has explicitly approved the
    merge in this conversation."""
    return _quiet(session.merge, db(), job_id)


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
