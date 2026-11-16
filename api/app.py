"""FastAPI layer under the Gadget Forge UI. `uvicorn api.app:app --reload`
The UI owns no data: it creates jobs and reads Atlas."""
import json
import os
import re
import signal
import subprocess
from pathlib import Path

from bson import ObjectId
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pymongo import MongoClient

import forge
from api.supervisor import supervisor
from forge import gitops, ledger
from forge.plan import load_catalogue

forge.require_config()
app = FastAPI(title="Gadget Forge runner API")
_db = None


def db():
    global _db
    if _db is None:
        _db = MongoClient(os.environ["MONGODB_URI"])[os.environ.get("MONGODB_DB", "forge")]
    return _db


def _j(doc):
    return json.loads(json.dumps(doc, default=str))


class Forge(BaseModel):
    prompt: str
    user: str = "demo"
    slug: str | None = None


@app.post("/jobs")
def create_job(body: Forge):
    """No slug: a new idea (its own folder, lands on main when its gates pass).
    With the slug of an existing idea: a change on a branch of that idea, ending in a merge review."""
    if body.slug and db().jobs.find_one({"createdBy": body.user, "ideaSlug": body.slug}):
        slug, evolve = body.slug, True
    else:
        base = re.sub(r"[^a-z0-9]+", "-", body.prompt.lower())[:32].strip("-") or "idea"
        slug, n = base, 2
        while db().jobs.find_one({"createdBy": body.user, "ideaSlug": slug}):
            slug, n = f"{base}-{n}", n + 1
        evolve = False
    job_id = ledger.create_job(db(), slug, body.prompt, body.user, evolve=evolve)
    return {"jobId": str(job_id), "slug": slug, "kind": "evolve" if evolve else "new"}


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


def _transition(job_id, from_status, to_status, extra=None):
    upd = {"$set": {"status": to_status}}
    if extra:
        upd.update(extra)
    r = db().jobs.update_one({"_id": ObjectId(job_id), "status": {"$in": from_status}}, upd)
    if not r.modified_count:
        raise HTTPException(409, f"job is not in {from_status}")
    return {"status": to_status}


@app.post("/jobs/{job_id}/cancel")
def cancel(job_id: str):
    return _transition(job_id, ["queued", "running", "awaiting_merge"], "cancel")


@app.post("/jobs/{job_id}/merge")
def merge(job_id: str):
    return _transition(job_id, ["awaiting_merge"], "merge_approved")


@app.post("/jobs/{job_id}/reverify")
def reverify(job_id: str):
    """Re-queue as a new run. Gates whose dependsOn hashes are unchanged are skipped by the runner."""
    return _transition(job_id, ["awaiting_merge", "done", "failed", "cancel"], "queued",
                       {"$inc": {"run": 1}})


# ---- runner supervision (active when started with `python -m gadgetforge`) ----------------------
@app.on_event("startup")
def _start_runner():
    if os.environ.get("GF_SUPERVISE") == "1":
        supervisor.start()


@app.on_event("shutdown")
def _stop_runner():
    supervisor.kill()


@app.post("/runner/kill")
def runner_kill():
    return {"killed": supervisor.kill(), **supervisor.status()}


@app.post("/runner/start")
def runner_start():
    return {"started": supervisor.start(), **supervisor.status()}


@app.get("/state")
def state(job: str | None = None, after: int = 0):
    """Everything the page needs in one poll: job, ledger, runner status, new runner log lines."""
    out = {"runner": supervisor.status() if os.environ.get("GF_SUPERVISE") == "1"
           else {"supervised": False, "alive": None},
           "log": supervisor.tail(after), "job": None, "actions": []}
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
    out = {"connections": json.loads(_design_file(job_id, "phase-5/connections.json")),
           "design": json.loads(_design_file(job_id, "phase-5/design.json")),
           "firmware": _design_file(job_id, "phase-5/firmware/firmware.ino").decode(),
           "wiring_md": _design_file(job_id, "phase-5/wiring.md").decode()}
    try:
        out["checks"] = json.loads(_design_file(job_id, "phase-5/checks.json"))
    except HTTPException:
        out["checks"] = None
    return out


@app.get("/ideas")
def ideas(user: str = "demo"):
    """One entry per idea folder, newest first, with the state of its latest job."""
    out = {}
    for j in db().jobs.find({"createdBy": user}).sort("createdAt", 1):
        e = out.setdefault(j["ideaSlug"], {"slug": j["ideaSlug"], "title": j["prompt"], "jobs": 0})
        e["jobs"] += 1
        e["status"] = j["status"]
        e["gates"] = [g["status"] for g in j["gates"]]
        e["updated"] = j["createdAt"]
    on_main = {i["slug"] for i in db().ideas.find({"userId": user})}
    for e in out.values():
        e["onMain"] = e["slug"] in on_main
    return _j(sorted(out.values(), key=lambda e: e["updated"], reverse=True))


@app.get("/thread")
def thread(slug: str, user: str = "demo", after: int = 0):
    """Everything the idea screen needs in one poll: every job on this idea with its ledger."""
    jobs = []
    for j in db().jobs.find({"createdBy": user, "ideaSlug": slug}).sort("createdAt", 1):
        jobs.append({"job": j, "actions": list(db().actions.find({"jobId": j["_id"]}).sort("ts", 1))})
    return _j({"runner": supervisor.status() if os.environ.get("GF_SUPERVISE") == "1"
               else {"supervised": False, "alive": None},
               "log": supervisor.tail(after), "jobs": jobs})


@app.get("/jobs/{job_id}/model.stl")
def model_stl(job_id: str):
    return Response(_design_file(job_id, "phase-6/enclosure.stl"), media_type="model/stl")


@app.get("/jobs/{job_id}/enclosure")
def enclosure(job_id: str):
    return json.loads(_design_file(job_id, "phase-6/enclosure.json"))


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


@app.get("/library/trays/{name}")
def tray_file(name: str):
    f = (TRAYS / name).resolve()
    if f.parent != TRAYS.resolve() or f.suffix not in (".stl", ".step", ".json") or not f.exists():
        raise HTTPException(404)
    media = {".stl": "model/stl", ".step": "application/step", ".json": "application/json"}[f.suffix]
    return Response(f.read_bytes(), media_type=media, headers={"Content-Disposition": f'inline; filename="{f.name}"'})


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="ui")
