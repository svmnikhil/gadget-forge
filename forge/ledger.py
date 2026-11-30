"""Jobs queue + actions ledger. Every function takes a pymongo Database so tests can inject one."""
from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument

from .plan import plan_gates

LEASE_STEP_S = 60     # each renewal buys this much
LEASE_CAP_S = 300     # hard cap per lease


def now():
    return datetime.now(timezone.utc)


def _aware(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ---- job creation (called by the API, before any runner moves) -------------------------------
def create_job(db, idea_slug, prompt, user, scope=None, steps_override=None, evolve=None, fresh=False):
    """A new idea goes straight to main once its gates pass (it IS the idea's first commit).
    A change to an existing idea runs on a branch and needs a human merge review."""
    if evolve is None:
        evolve = db.ideas.find_one({"userId": user, "slug": idea_slug}) is not None
    gates, steps = plan_gates(scope)
    if fresh:                                  # a new version, designed from nothing: every gate, no merge review
        evolve = False
    if not evolve:
        gates = [g for g in gates if g["check"] != "human"]
    else:
        gates = [g for g in gates if g["check"] != "gate_choices"]      # a change keeps the choices the idea was made with
    if steps_override:
        steps.update(steps_override)
    job = {"ideaSlug": idea_slug, "branch": None, "prompt": prompt, "createdBy": user,
           "createdAt": now(), "status": "queued", "leaseUntil": None, "leaseStart": None,
           "runnerId": None, "requeues": 0, "gates": gates,
           "kind": "version" if fresh and db.ideas.find_one({"userId": user, "slug": idea_slug}) else "evolve" if evolve else "new"}
    job_id = db.jobs.insert_one(job).inserted_id
    db.jobs.update_one({"_id": job_id}, {"$set": {"branch": f"{idea_slug}/{job_id}"}})
    rows = []
    for g in gates:
        for s in steps[g["gateId"]]:
            rows.append(_row(job_id, g["gateId"], s["kind"], s["label"], planned=True))
        rows.append(_row(job_id, g["gateId"], "gate", g["check"], planned=True))
        if g["check"] != "human":
            rows.append(_row(job_id, g["gateId"], "commit", "commit", planned=True))
    db.actions.insert_many(rows)
    return job_id


def _row(job_id, gate_id, kind, label, planned=False, status="pending", attempt=1, **extra):
    return {"jobId": job_id, "gateId": gate_id, "kind": kind, "label": label, "status": status,
            "attempt": attempt, "planned": planned, "ts": now(), **extra}


# ---- lease ------------------------------------------------------------------------------------
def lease(db, runner_id):
    """Atomically claim a queued job, or a running one whose lease expired (its runner is gone)."""
    t = now()
    return db.jobs.find_one_and_update(
        {"$or": [{"status": "queued"}, {"status": "running", "leaseUntil": {"$lt": t}}]},
        {"$set": {"status": "running", "runnerId": runner_id, "leaseStart": t,
                  "leaseUntil": t + timedelta(seconds=LEASE_STEP_S)}},
        sort=[("createdAt", 1)], return_document=ReturnDocument.AFTER)


def renew(db, job_id, runner_id):
    """Call per node and per tool call. Returns False when another runner has taken the job."""
    r = db.jobs.update_one({"_id": job_id, "runnerId": runner_id, "status": "running"},
                           {"$set": {"leaseUntil": now() + timedelta(seconds=LEASE_STEP_S)}})
    return bool(r.matched_count)


def recent_lessons(db, user, gate_id, limit=3):
    """Lessons from earlier failures of this gate, newest first. Works without embeddings."""
    return [d["text"] for d in db.learnings.find({"userId": user, "gate": gate_id, "kind": "lesson"})
            .sort("ts", -1).limit(limit)]


def cancelled(db, job_id):
    return db.jobs.find_one({"_id": job_id}, {"status": 1})["status"] == "cancel"


def set_job(db, job_id, **fields):
    db.jobs.update_one({"_id": job_id}, {"$set": fields})


def set_gate_status(db, job_id, gate_id, status):
    db.jobs.update_one({"_id": job_id, "gates.gateId": gate_id},
                       {"$set": {"gates.$.status": status}})


# ---- ledger -----------------------------------------------------------------------------------
def begin_execution(db, job_id, gate_id, exec_id):
    """A role is about to (re)do a gate's work. Anything an earlier execution sent but never got
    verified (a crashed runner, a failed attempt) is marked superseded and stays 'sent' forever."""
    db.actions.update_many({"jobId": job_id, "gateId": gate_id, "status": "sent",
                            "execId": {"$ne": exec_id}}, {"$set": {"superseded": True}})


def record_sent(db, job_id, gate_id, kind, label, attempt=1, exec_id=None, **extra):
    """Flip the planned pending row if there is one; otherwise append an unplanned row."""
    q = {"jobId": job_id, "gateId": gate_id, "kind": kind, "label": label, "status": "pending"}
    upd = {"$set": {"status": "sent", "attempt": attempt, "execId": exec_id, "ts": now(), **extra}}
    if db.actions.update_one(q, upd).modified_count:
        return
    db.actions.insert_one(_row(job_id, gate_id, kind, label, status="sent", attempt=attempt,
                               execId=exec_id, **extra))


def record_gate(db, job_id, gate_id, check, attempt, passed, input_hash, system_hashes, output,
                exec_id=None):
    doc = {"status": "verified" if passed else "failed", "passed": passed, "inputHash": input_hash,
           "systemHashes": system_hashes, "output": output, "attempt": attempt, "ts": now()}
    q = {"jobId": job_id, "gateId": gate_id, "kind": "gate", "status": "pending"}
    if not db.actions.update_one(q, {"$set": doc}).modified_count:
        db.actions.insert_one({**_row(job_id, gate_id, "gate", check), **doc})
    if passed:  # the gate verdict is what turns sent into verified
        db.actions.update_many({"jobId": job_id, "gateId": gate_id, "status": "sent",
                                "execId": exec_id},
                               {"$set": {"status": "verified", "evidence": input_hash}})
    set_gate_status(db, job_id, gate_id, "verified" if passed else "failed")


def record_commit(db, job_id, gate_id, sha):
    q = {"jobId": job_id, "gateId": gate_id, "kind": "commit", "status": "pending"}
    upd = {"$set": {"status": "verified", "commitSha": sha, "ts": now()}}
    if not db.actions.update_one(q, upd).modified_count:
        db.actions.insert_one(_row(job_id, gate_id, "commit", "commit", status="verified",
                                   commitSha=sha))


def gate_cache_hit(db, job_id, gate_id, system_hashes):
    """Resume + system-change in one lookup: a gate is skipped only if it passed AND every
    system it depends on still has the hash it was verified against."""
    row = db.actions.find_one({"jobId": job_id, "gateId": gate_id, "kind": "gate", "passed": True},
                              sort=[("ts", -1)])
    return bool(row) and row.get("systemHashes") == system_hashes and not row.get("reopened")


def reopen(db, job_id, gate_ids, why):
    """The acceptance review sent the design back: these gates' last passes no longer stand."""
    for gid in gate_ids:
        row = db.actions.find_one({"jobId": job_id, "gateId": gid, "kind": "gate", "passed": True}, sort=[("ts", -1)])
        if row:
            db.actions.update_one({"_id": row["_id"]}, {"$set": {"reopened": True, "reopenedWhy": why[:400]}})
        set_gate_status(db, job_id, gid, "pending")
