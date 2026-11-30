"""FastAPI layer under the Gadget Forge viewer (`python -m gadgetforge` starts it with the conversation runner).
The viewer reads the ledger, queues the user's messages for the runner, and is where merges are approved."""
import json
import time
import os
import re
import signal
import subprocess
import threading
from pathlib import Path

from bson import ObjectId
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import forge
from forge import gitops, session, thread, toolchain, views
from forge.plan import load_catalogue
from forge.runner import Runner

forge.require_config()
app = FastAPI(title="Gadget Forge viewer API")
_db = None
RUNNER = None          # set by `python -m gadgetforge`; a passive one answers status questions otherwise


def runner():
    global RUNNER
    if RUNNER is None:
        RUNNER = Runner(db)
    return RUNNER


def db():
    global _db
    if _db is None:
        _db = forge.connect()
    return _db


def _j(doc):
    return json.loads(json.dumps(doc, default=str))


class Forge(BaseModel):
    prompt: str
    user: str = "demo"
    slug: str | None = None


@app.get("/jobs")
def list_jobs():
    return _j(list(db().jobs.find().sort("createdAt", -1).limit(20)))


@app.get("/jobs/{job_id}")
def get_job(job_id: str):
    job = db().jobs.find_one({"_id": ObjectId(job_id)})
    if not job:
        raise HTTPException(404)
    actions = list(db().actions.find({"jobId": job["_id"]}).sort("ts", 1))
    return _j({"job": job, "actions": actions})


from fastapi.responses import JSONResponse


@app.middleware("http")
async def _no_stale_ui(request, call_next):
    # stale cached JS/CSS made "fixed" UI bugs reappear; the viewer is local, caching buys nothing
    resp = await call_next(request)
    if request.url.path.endswith((".js", ".css", ".html")) or request.url.path in ("/", ""):
        resp.headers["Cache-Control"] = "no-cache"
    return resp



@app.exception_handler(Exception)
async def _unhandled(request, exc):
    # the viewer shows this text in a toast; a silent 500 looks like a dead button
    return JSONResponse(status_code=500, content={"error": f"{type(exc).__name__}: {exc}"})


@app.post("/jobs/{job_id}/cancel")
def cancel(job_id: str):
    return session.cancel(db(), job_id)


@app.post("/jobs/{job_id}/merge")
def merge(job_id: str):
    """The user approving a change from the page is the human merge review."""
    r = session.merge(db(), job_id)
    if not r["merged"]:
        raise HTTPException(409, r["reason"])
    job = db().jobs.find_one({"_id": ObjectId(job_id)})
    thread.say(db(), job["createdBy"], job["ideaSlug"], "Merged into the idea on main from the viewer.", "viewer",
               role="event", job_id=job_id)
    return _j(r)


class Picks(BaseModel):
    picks: dict[str, str]


@app.get("/jobs/{job_id}/choices")
def choices_offered(job_id: str):
    return session.offered_choices(db(), job_id)


@app.post("/jobs/{job_id}/choices")
def choices_made(job_id: str, body: Picks):
    r = session.choose(db(), job_id, body.picks, "user, in the viewer")
    if not r.get("chosen"):
        raise HTTPException(409, r.get("reason", "the choices could not be recorded"))
    return r


@app.get("/jobs/{job_id}/summary")
def change_summary(job_id: str):
    job = db().jobs.find_one({"_id": ObjectId(job_id)})
    if not job:
        raise HTTPException(404)
    return _j(views.summary(db(), job))


@app.get("/jobs/{job_id}/reviews")
def job_reviews(job_id: str):
    """Full review findings, fetched when the user opens a review (the thread poll carries summaries only)."""
    return _j(list(db().reviews.find({"jobId": ObjectId(job_id)}).sort("ts", 1)))


@app.get("/state")
def state(job: str | None = None, after: int = 0):
    """Everything the page needs in one poll: job, ledger, runner status, new runner log lines."""
    out = {"job": None, "actions": []}
    j = (db().jobs.find_one({"_id": ObjectId(job)}) if job
         else db().jobs.find_one(sort=[("createdAt", -1)]))
    if j:
        out["job"] = j
        out["actions"] = list(db().actions.find({"jobId": j["_id"]}).sort("ts", 1))
    return _j(out)


def _design_file(job_id, rel):
    """Read a design file from the job's branch (or main once merged): only committed, gate-verified
    content is ever shown."""
    job = db().jobs.find_one({"_id": ObjectId(job_id)})
    if not job:
        raise HTTPException(404)
    path = f"ideas/{job['createdBy']}/{job['ideaSlug']}/{rel}"
    r = subprocess.run(["git", "show", f"{job['branch']}:{path}"], cwd=gitops.repo(), capture_output=True)
    if r.returncode != 0:
        raise HTTPException(404, "not committed yet")
    return r.stdout


@app.get("/jobs/{job_id}/schematic.svg")
def schematic_svg(job_id: str):
    return Response(_design_file(job_id, "phase-5/schematic.svg"), media_type="image/svg+xml")


@app.get("/jobs/{job_id}/schematic.pdf")
def schematic_pdf(job_id: str):
    return Response(_design_file(job_id, "phase-5/schematic.pdf"), media_type="application/pdf")


@app.get("/jobs/{job_id}/bom")
def bom(job_id: str):
    from forge.tray import bench_parts
    cat = {**load_catalogue(), **bench_parts()}
    lines = []
    for line in json.loads(_design_file(job_id, "phase-5/bom.json")):
        part = cat.get(line.get("partId"), {})
        qty = line.get("qty", 1)
        lines.append({"partId": line.get("partId"), "name": part.get("name", "?") + (f" {line['value']}" if line.get("value") else ""), "qty": qty,
                      "ref": line.get("ref", ""), "reusable": bool(line.get("reusable")),
                      "vendor": part.get("vendor", ""), "cost": round(part.get("unitCost1", 0) * qty, 2)})
    return {"lines": lines, "total": round(sum(x["cost"] for x in lines), 2)}


@app.get("/jobs/{job_id}/bench")
def bench_design(job_id: str):
    """The committed, gate-verified benchtop design: wiring, checks, firmware and the wiring table."""
    from forge import bench as _bench
    from forge.tray import bench_parts
    out = {"connections": _bench.dimension(json.loads(_design_file(job_id, "phase-5/connections.json")), bench_parts()),
           "design": json.loads(_design_file(job_id, "phase-5/design.json")),
           "wiring_md": _design_file(job_id, "phase-5/wiring.md").decode()}
    try:
        out["firmware"] = _design_file(job_id, "phase-5/firmware/firmware.ino").decode()
    except HTTPException:                         # the wiring is verified before the firmware is written
        out["firmware"] = ""
    try:
        out["checks"] = json.loads(_design_file(job_id, "phase-5/checks.json"))
    except HTTPException:
        out["checks"] = None
    try:                                           # the firmware gate's checks join the wiring gate's
        fw = json.loads(_design_file(job_id, "phase-5/firmware/checks.json"))
        out["checks"] = {**(out["checks"] or {}), "checks": (out["checks"] or {}).get("checks", []) + fw.get("checks", []),
                         "not_checked": (out["checks"] or {}).get("not_checked", []) + fw.get("not_checked", []),
                         "screens": fw.get("screens", [])}
    except HTTPException:
        if out["checks"] is not None:
            out["checks"]["not_checked"] = out["checks"].get("not_checked", []) + ["the firmware: not written or checked yet"]
    j = db().jobs.find_one({"_id": ObjectId(job_id)}, {"bringup_measured": 1}) or {}
    out["measured"] = j.get("bringup_measured") or {}
    return out


@app.get("/jobs/{job_id}/screens/{name}")
def screen_picture(job_id: str, name: str):
    """What the simulated display showed in one scenario, as the firmware gate saved it."""
    if not re.fullmatch(r"[a-z0-9-]{1,60}\.png", name):
        raise HTTPException(404)
    return Response(_design_file(job_id, f"phase-5/firmware/screens/{name}"), media_type="image/png")


class Recheck(BaseModel):
    sense_volts: dict[str, list[float]] = {}


@app.post("/jobs/{job_id}/recheck")
def recheck_firmware(job_id: str, body: Recheck | None = None):
    """Run the firmware gate's code again on the committed design, with the tools installed now. No model runs and
    the committed design and its recorded gate result are not changed: the answer is returned and nothing kept.
    `sense_volts` ({reading name: [volts at 0, volts at 1]}) tries a sensor's voltages on a design that was wired
    before the wiring had to state them."""
    import base64
    import tempfile
    from forge.gates_firmware import gate_firmware_bench
    with tempfile.TemporaryDirectory(prefix="gf-recheck-") as tmp:
        for rel in ("phase-5/design.json", "phase-5/firmware/firmware.ino", "phase-3/behaviour.json"):
            try:
                data = _design_file(job_id, rel)
            except HTTPException:
                continue
            p = Path(tmp) / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        df = Path(tmp) / "phase-5" / "design.json"
        if body and body.sense_volts and df.exists():
            design = json.loads(df.read_text())
            for m in design.get("pin_modes", []):
                v = body.sense_volts.get(m.get("reads") or "")
                if v and len(v) == 2:
                    m["volts_at_0"], m["volts_at_1"] = v
            df.write_text(json.dumps(design))
        passed, output, _ = gate_firmware_bench(tmp)
        cf = Path(tmp) / "phase-5" / "firmware" / "checks.json"
        result = json.loads(cf.read_text()) if cf.exists() else {"checks": [], "not_checked": [], "screens": []}
        for shot in result.get("screens", []):
            png = Path(tmp) / "phase-5" / "firmware" / "screens" / shot["file"]
            shot["png"] = "data:image/png;base64," + base64.b64encode(png.read_bytes()).decode()
    return {"passed": passed, "output": output, **result}


@app.post("/jobs/{job_id}/recheck-body")
def recheck_body(job_id: str):
    """Run the body gate's code again on a committed design, with today's checks. No model runs and nothing
    committed changes: the design's files are copied out, checked, and the answer returned."""
    import tempfile
    from forge.gates_body import gate_body
    job = db().jobs.find_one({"_id": ObjectId(job_id)})
    if not job:
        raise HTTPException(404)
    prefix = f"ideas/{job['createdBy']}/{job['ideaSlug']}/"
    ls = subprocess.run(["git", "ls-tree", "-r", "--name-only", job["branch"], prefix], cwd=gitops.repo(), capture_output=True, text=True)
    with tempfile.TemporaryDirectory(prefix="gf-recheck-body-") as tmp:
        for name in ls.stdout.split():
            rel = name[len(prefix):]
            if not rel.startswith(("phase-0/", "phase-1/", "phase-5/", "phase-6/")) and rel != "idea.md":
                continue
            p = Path(tmp) / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(_design_file(job_id, rel))
        passed, output, _ = gate_body(tmp)
        cf = Path(tmp) / "phase-6" / "checks.json"
        return {"passed": passed, "output": output, **(json.loads(cf.read_text()) if cf.exists() else {})}


class Measured(BaseModel):
    idx: int
    value: str = ""


@app.post("/jobs/{job_id}/bringup")
def bringup_save(job_id: str, body: Measured):
    """A measured bring-up value from the bench; the future bench_verified gate reads these."""
    db().jobs.update_one({"_id": ObjectId(job_id)}, {"$set": {f"bringup_measured.{int(body.idx)}":
                         {"value": body.value.strip()[:80], "ts": time.time()}}})
    return {"ok": True}


@app.get("/ideas")
def ideas(user: str = "demo"):
    """One entry per idea, newest first: what is on main and the change waiting for the user."""
    return views.overview(db(), user, active_slugs=runner().active.keys())


def _review_summaries(job_id):
    out = []
    for r in db().reviews.find({"jobId": job_id}).sort("ts", 1):
        fs = r.get("findings", [])
        out.append({"gateId": r["gateId"], "verdict": r["verdict"], "findings": len(fs),
                    "blocking": sum(1 for f in fs if f.get("severity") == "blocking"), "ts": r["ts"]})
    return out


@app.get("/thread")
def thread_view(slug: str, user: str = "demo", after: int = 0):
    """Everything the idea screen needs in one poll: every job with its ledger and real state, the conversation,
    and the Claude Code run in progress. Reviews come as summaries; full findings via /jobs/{id}/reviews."""
    cur = views._Hashes()
    active = runner().active
    jobs = []
    for j in db().jobs.find({"createdBy": user, "ideaSlug": slug}).sort("createdAt", 1):
        jobs.append({"job": j, "state": views.job_state(db(), j, cur, active_run=slug in active),
                     "actions": list(db().actions.find({"jobId": j["_id"]}).sort("ts", 1)),
                     "reviews": _review_summaries(j["_id"])})
    run = db().runs.find_one({"userId": user, "slug": slug, "status": "running"}, sort=[("startedAt", -1)])
    return _j({"jobs": jobs, "messages": thread.messages(db(), user, slug), "run": run,
               "runner": runner().status(db())})


class Say(BaseModel):
    user: str = "demo"
    slug: str | None = None
    text: str


@app.post("/messages")
def post_message(body: Say):
    """The user typing in the viewer: queued for Claude Code (or kept until conversations are turned on)."""
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "empty message")
    mid = thread.queue(db(), body.user, body.slug or thread.NEW_IDEA, text)
    st = runner().status(db())
    return {"queued": True, "id": str(mid), "runnerEnabled": st["enabled"], "claude": st["claude"]}


@app.get("/messages/pending")
def pending_new(user: str = "demo"):
    """New-idea messages still waiting for (or being worked on by) Claude Code, for the home page."""
    return _j(list(db().messages.find({"userId": user, "slug": thread.NEW_IDEA}).sort("ts", -1).limit(10)))


@app.get("/runner")
def runner_status(user: str = "demo"):
    return _j(runner().status(db()))


class RunnerSettings(BaseModel):
    user: str = "demo"
    enabled: bool


@app.put("/runner")
def runner_settings(body: RunnerSettings):
    db().settings.update_one({"_id": body.user}, {"$set": {"runner.enabled": body.enabled}}, upsert=True)
    return _j(runner().status(db()))


@app.post("/runs/{slug}/stop")
def stop_run(slug: str):
    return {"stopped": runner().stop_run(slug)}


@app.get("/toolchain")
def toolchain_report():
    return toolchain.report()


@app.post("/toolchain/solidcraft")
def solidcraft_selftest():
    """Prove Solidcraft works on this computer: model a box, save it, rebuild it and measure it. The first call
    downloads Solidcraft's program."""
    from forge import solidcraft
    return {**solidcraft.smoke(), "version": solidcraft.version(), "command": solidcraft.cli()}


@app.get("/jobs/{job_id}/body")
def body_design(job_id: str):
    """The committed printed body: what Archie declared, the gate's checks and the files to print."""
    decl = json.loads(_design_file(job_id, "phase-6/body.json"))
    try:
        checks = json.loads(_design_file(job_id, "phase-6/checks.json"))
    except HTTPException:
        checks = None
    return {**decl, "checks": checks}


@app.get("/jobs/{job_id}/body/{name}")
def body_file(job_id: str, name: str):
    if not re.fullmatch(r"[A-Za-z0-9_. -]{1,80}\.(png|stl|step|sc)", name) or ".." in name:
        raise HTTPException(404)
    media = {"png": "image/png", "stl": "model/stl", "step": "application/step", "sc": "application/octet-stream"}[name.rsplit(".", 1)[1]]
    return Response(_design_file(job_id, f"phase-6/{name}"), media_type=media,
                    headers={} if media == "image/png" else {"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/jobs/{job_id}/model.stl")
def model_stl(job_id: str):
    return Response(_design_file(job_id, "phase-6/enclosure.stl"), media_type="model/stl")


@app.get("/jobs/{job_id}/enclosure")
def enclosure(job_id: str):
    return json.loads(_design_file(job_id, "phase-6/enclosure.json"))


# ---- the swarm: unattended forges of the projects in swarm/projects.yaml -----------------------------
@app.get("/swarm/projects")
def swarm_projects():
    from swarm import forge_run
    return list(forge_run.projects().values())


@app.get("/swarm/runs")
def swarm_runs():
    from swarm import forge_run
    from swarm.gate import GATE
    return {"running": GATE.state()["running"], "runs": forge_run.records()}


@app.post("/swarm/forge/{project_id}")
def swarm_forge(project_id: str):
    """Start one unattended forge of a project. It runs in this process, so it takes its turn with everything else."""
    from swarm import forge_run
    from swarm.gate import GATE
    project = forge_run.projects().get(project_id)
    if not project:
        raise HTTPException(404, "no such project")
    if GATE.state()["running"] or GATE.state()["peopleWaiting"]:
        raise HTTPException(409, "another session is running; try again when it has finished")
    threading.Thread(target=forge_run.run, args=(db(), project), daemon=True, name="gf-swarm-forge").start()
    return {"started": True, "project": project_id}


# ---- the viewer updates itself: gadgetforge/update.py ------------------------------------------------
class UpdateAsk(BaseModel):
    branch: str | None = None


@app.get("/update")
def update_status():
    from gadgetforge import update as upd
    from swarm.gate import GATE
    return {**upd.status(), "running": GATE.state()["running"]}


@app.post("/update")
def update_now(body: UpdateAsk):
    """Fetch the branch, check the new code loads, then restart on it. Refused while a session runs."""
    from gadgetforge import update as upd
    from swarm.gate import GATE
    try:
        r = upd.update(body.branch, busy=lambda: bool(GATE.state()["running"] or GATE.state()["peopleWaiting"]))
    except upd.UpdateRefused as e:
        raise HTTPException(409, str(e))
    if r["restart"]:
        threading.Timer(1.0, upd.restart).start()          # answer first, then restart
    return r


_stopping = False


@app.on_event("startup")
def _stop_streams_on_ctrl_c():
    """Open /stream connections would otherwise keep uvicorn 'shutting down' forever.
    Chain onto uvicorn's own handlers: set a flag the streams watch, then let uvicorn proceed."""
    def chain(sig):
        previous = signal.getsignal(sig)

        def handler(signum, frame):
            global _stopping
            _stopping = True
            if callable(previous):
                previous(signum, frame)
        signal.signal(sig, handler)
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            chain(sig)
        except ValueError:      # not the main thread (e.g. under a test client)
            pass


@app.get("/stream")
async def stream(request: Request):
    """Server-sent events from change streams on jobs + actions (needs Atlas / a replica set)."""
    async def gen():
        pipeline = [{"$match": {"ns.coll": {"$in": ["jobs", "actions"]}}}]
        cs = await run_in_threadpool(lambda: db().watch(pipeline, full_document="updateLookup",
                                                        max_await_time_ms=1000))
        try:
            while not _stopping and not await request.is_disconnected():
                ev = await run_in_threadpool(cs.try_next)     # returns None after at most ~1s
                if ev is None:
                    yield ": keep-alive\n\n"
                    continue
                payload = {"coll": ev["ns"]["coll"], "op": ev["operationType"],
                           "doc": ev.get("fullDocument")}
                yield f"data: {json.dumps(payload, default=str)}\n\n"
        finally:
            await run_in_threadpool(cs.close)
    return StreamingResponse(gen(), media_type="text/event-stream")


# ---- bench tray library and per-user bench settings ------------------------------------------------
TRAYS = Path(__file__).resolve().parent.parent / "library" / "trays"


class BenchSettings(BaseModel):
    user: str = "demo"
    printerId: str = "generic-220"
    boardId: str | None = None
    breadboardId: str | None = None


def _fits(bbox, bed):
    return bbox[2] <= bed[2] and ((bbox[0] <= bed[0] and bbox[1] <= bed[1]) or (bbox[1] <= bed[0] and bbox[0] <= bed[1]))


def _bench_view(user):
    from forge import tray
    saved = db().settings.find_one({"_id": user}) or {}
    printers, parts = tray.printers(), tray.bench_parts()
    printer = printers.get(saved.get("printerId")) or printers["generic-220"]
    manifest = json.loads((TRAYS / "manifest.json").read_text()) if (TRAYS / "manifest.json").exists() else {"pieces": []}
    pieces = [{**pc, "fitsPrinter": _fits(pc["bbox"], printer["bed_mm"])} for pc in manifest["pieces"]]
    suggestion = tray.suggest(saved.get("boardId"), saved.get("breadboardId")) if saved.get("breadboardId") else None
    return {"onboarded": bool(saved.get("breadboardId")), "settings": {k: saved.get(k) for k in ("printerId", "boardId", "breadboardId")},
            "printer": printer, "printers": list(printers.values()),
            "boards": [{"partId": p["partId"], "name": p["name"]} for p in parts.values() if p["category"] == "dev_board"],
            "breadboards": [{"partId": p["partId"], "name": p["name"]} for p in parts.values() if p["category"] == "breadboard"],
            "library": {k: v for k, v in manifest.items() if k != "pieces"}, "pieces": pieces, "suggestion": suggestion}


@app.get("/bench")
def bench(user: str = "demo"):
    return _bench_view(user)


@app.put("/bench")
def bench_save(body: BenchSettings):
    from forge import tray
    if body.printerId not in tray.printers():
        raise HTTPException(400, "unknown printer")
    parts = tray.bench_parts()
    for pid in (body.boardId, body.breadboardId):
        if pid and pid not in parts:
            raise HTTPException(400, f"unknown part {pid}")
    db().settings.update_one({"_id": body.user}, {"$set": {"printerId": body.printerId, "boardId": body.boardId,
                                                          "breadboardId": body.breadboardId}}, upsert=True)
    return _bench_view(body.user)


DEFAULT_VENDORS = [
    {"name": "Universal Solder (CANADUINO)", "url": "https://www.universal-solder.ca/", "country": "CA"},
    {"name": "Canada Robotix", "url": "https://canadarobotix.com/", "country": "CA"},
    {"name": "PCBoard.ca", "url": "https://www.pcboard.ca/", "country": "CA"},
    {"name": "Digi-Key Canada", "url": "https://www.digikey.ca/", "country": "CA storefront"},
]


@app.get("/vendors")
def vendors(user: str = "demo"):
    saved = db().settings.find_one({"_id": user}) or {}
    return {"vendors": saved.get("vendors") or DEFAULT_VENDORS, "default": not saved.get("vendors")}


class VendorList(BaseModel):
    user: str = "demo"
    vendors: list[dict]


@app.put("/vendors")
def vendors_save(body: VendorList):
    vs = [{"name": str(v.get("name", "")).strip()[:80], "url": str(v.get("url", "")).strip()[:200],
           "country": str(v.get("country", "")).strip()[:40]} for v in body.vendors if str(v.get("name", "")).strip()]
    db().settings.update_one({"_id": body.user}, {"$set": {"vendors": vs}}, upsert=True)
    return {"vendors": vs}


@app.get("/library/trays/{name}")
def tray_file(name: str):
    f = (TRAYS / name).resolve()
    if f.parent != TRAYS.resolve() or f.suffix not in (".stl", ".step", ".json") or not f.exists():
        raise HTTPException(404)
    media = {".stl": "model/stl", ".step": "application/step", ".json": "application/json"}[f.suffix]
    return Response(f.read_bytes(), media_type=media, headers={"Content-Disposition": f'inline; filename="{f.name}"'})


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="ui")
