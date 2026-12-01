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


def queue(db, user, slug, text, by="person"):
    """A message waiting for a crew session. `by` is "person" for someone typing in the viewer, "swarm" for the
    swarm's own forge: the viewer's runner takes only people's messages, the swarm hands its own to its turns."""
    mid = say(db, user, slug, text, "viewer", role="user", status="queued")
    db.messages.update_one({"_id": mid}, {"$set": {"by": by}})
    return mid


def messages(db, user, slug, limit=300):
    q = {"userId": user, "slug": slug}
    return list(db.messages.find(q).sort("ts", 1).limit(limit))


def wake(db, user, slug, text, by=None):
    """Gadget Forge's own note to the crew (a choice made, a part found, the review due), queued for whoever is
    driving this idea's forge: the swarm when its forge sent the last message here, else the person."""
    if by is None:
        last = db.messages.find_one({"userId": user, "slug": slug, "role": "user", "source": {"$ne": "system"}}, sort=[("ts", -1)])
        by = (last or {}).get("by") or "person"
    mid = say(db, user, slug, text, "system", role="user", status="queued")
    db.messages.update_one({"_id": mid}, {"$set": {"by": by}})
    return mid


def queued(db, by=None):
    q = {"role": "user", "status": "queued"}
    if by == "swarm":
        q["by"] = "swarm"
    elif by == "person":
        q["by"] = {"$ne": "swarm"}
    return list(db.messages.find(q).sort("ts", 1))


def take_for_run(db, user, slug, run_id):
    """People's messages for this idea that arrived while a crew session works on it: handed to that session now,
    and marked so the runner does not start another turn for them. Returns their texts, oldest first."""
    # Gadget Forge's own notes (the review is due, a part was found) are for the next session the runner starts, never
    # for the one at work: the review must be done by a session that did not design the gadget
    got = list(db.messages.find({"userId": user, "slug": slug, "role": "user", "status": "queued", "by": {"$ne": "swarm"},
                                 "source": {"$ne": "system"}}).sort("ts", 1))
    if got:
        db.messages.update_many({"_id": {"$in": [m["_id"] for m in got]}},
                                {"$set": {"status": "sent", "runId": run_id, "midRun": True}})
    return [m["text"] for m in got]


def mark(db, ids, status, run_id=None):
    upd = {"status": status}
    if run_id:
        upd["runId"] = run_id
    db.messages.update_many({"_id": {"$in": list(ids)}}, {"$set": upd})


def adopt(db, user, run_id, slug):
    """A new-idea run created its slug: move that run's messages onto the idea's thread."""
    db.messages.update_many({"userId": user, "slug": NEW_IDEA, "runId": run_id}, {"$set": {"slug": slug}})
