"""FastAPI layer under the Gadget Forge UI. `uvicorn api.app:app --reload`
The UI owns no data: it creates jobs and reads Atlas."""
import json
import os
import re
import signal
from pathlib import Path

from bson import ObjectId
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pymongo import MongoClient

import forge
from forge import ledger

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
    slug = body.slug or re.sub(r"[^a-z0-9]+", "-", body.prompt.lower())[:32].strip("-")
    return {"jobId": str(ledger.create_job(db(), slug, body.prompt, body.user))}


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
    return _transition(job_id, ["queued", "running"], "cancel")


@app.post("/jobs/{job_id}/merge")
def merge(job_id: str):
    return _transition(job_id, ["awaiting_merge"], "merge_approved")


@app.post("/jobs/{job_id}/reverify")
def reverify(job_id: str):
    """Re-queue as a new run. Gates whose dependsOn hashes are unchanged are skipped by the runner."""
    return _transition(job_id, ["awaiting_merge", "done", "failed", "cancel"], "queued",
                       {"$inc": {"run": 1}})


@app.get("/ideas")
def ideas():
    return _j(list(db().ideas.find()))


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
        chain(sig)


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


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="ui")
