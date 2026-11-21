"""One conversation per idea, shared by the viewer and Claude desktop.

Every message records where it came from (source) so either surface can show who said what:
  viewer   - the user typing in the viewer
  desktop  - Claude in the desktop app (forge_say from the plugin)
  headless - Claude Code launched by the viewer (forge_say from the headless run)
  system   - Gadget Forge itself (runner started, runner error)
A user message from the viewer waits in the queue until the viewer's runner hands it to Claude Code.
"""
from bson import ObjectId

from . import ledger

SOURCES = ("viewer", "desktop", "headless", "system")
NEW_IDEA = "__new__"     # a message that starts an idea; Claude's forge_start gives it a slug


def say(db, user, slug, text, source, role="assistant", job_id=None, status=None, run_id=None, kind="text"):
    if source not in SOURCES:
        source = "system"
    doc = {"userId": user, "slug": slug or NEW_IDEA, "text": str(text)[:6000], "source": source, "role": role,
           "kind": kind, "ts": ledger.now()}
    if job_id:
        doc["jobId"] = ObjectId(str(job_id))
    if status:
        doc["status"] = status
    if run_id:
        doc["runId"] = run_id
    return db.messages.insert_one(doc).inserted_id


def queue(db, user, slug, text):
    """A message typed in the viewer, waiting for the runner."""
    return say(db, user, slug, text, "viewer", role="user", status="queued")


def messages(db, user, slug, limit=300):
    q = {"userId": user, "slug": slug}
    return list(db.messages.find(q).sort("ts", 1).limit(limit))


def queued(db):
    return list(db.messages.find({"role": "user", "status": "queued"}).sort("ts", 1))


def mark(db, ids, status, run_id=None):
    upd = {"status": status}
    if run_id:
        upd["runId"] = run_id
    db.messages.update_many({"_id": {"$in": list(ids)}}, {"$set": upd})


def adopt(db, user, run_id, slug):
    """A new-idea run created its slug: move that run's messages onto the idea's thread."""
    db.messages.update_many({"userId": user, "slug": NEW_IDEA, "runId": run_id}, {"$set": {"slug": slug}})
