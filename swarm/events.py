"""The live feed behind the Swarm page: one small record for each thing that happens.

Code writes a record when a turn starts or ends, when an agent's tool call names a file, when a check stage
gives its numbers, when an item moves in the queue, when the director acts, and when the swarm pauses. The page
holds one open connection and draws each record as it arrives; stored records are what replay plays back.

What a record may hold: who did it, what it touched, an item id, a status, a count, a file path. Never a file's
text, a search pattern, a request's words or anything shaped like a credential. `emit` never raises: the feed is
for watching, and watching must not be able to stop the work.
"""
import threading
import time
from collections import Counter

from . import queue

KEEP_DAYS = 7
MAX_LEN = 200
READS = {"find", "aggregate", "count", "distinct", "getMore", "listIndexes"}
WRITES = {"insert", "update", "delete", "findAndModify", "createIndexes", "create", "drop", "collMod"}
QUIET = {"swarm_events"}          # the feed reading itself is not news


def _safe(value):
    if isinstance(value, bool) or value is None or isinstance(value, (int, float)):
        return value
    text = str(value)[:MAX_LEN]
    return None if queue.SECRET_SHAPED.search(text) else text


def emit(db, kind, who, to=None, item=None, **facts):
    """Record one interaction. `who` did it, `to` is what it touched (a node on the map)."""
    try:
        doc = {"kind": str(kind), "who": _safe(who), "to": _safe(to), "item": _safe(item), "at": queue.now()}
        doc.update({k: _safe(v) for k, v in facts.items() if _safe(v) is not None})
        db.swarm_events.insert_one(doc)
        return doc
    except Exception:
        return None


def public(doc):
    out = {k: v for k, v in doc.items() if k != "_id"}
    out["id"] = str(doc["_id"])
    out["at"] = doc["at"].isoformat() if hasattr(doc.get("at"), "isoformat") else str(doc.get("at"))
    return out


def after(db, last=None, limit=300):
    """Events newer than the one with id `last`, oldest first."""
    from bson import ObjectId
    q = {}
    if last:
        try:
            q = {"_id": {"$gt": ObjectId(last)}}
        except Exception:
            q = {}
    return [public(d) for d in db.swarm_events.find(q).sort("_id", 1).limit(limit)]


def latest_id(db):
    d = db.swarm_events.find_one(sort=[("_id", -1)])
    return str(d["_id"]) if d else None


def history(db, since=None, turn=None, limit=3000):
    """Stored events for replay: one turn's, or everything since a moment."""
    q = {}
    if turn:
        q["turn"] = turn
    elif since:
        q["at"] = {"$gte": since}
    return [public(d) for d in db.swarm_events.find(q).sort("_id", 1).limit(limit)]


class DbTap:
    """Counts the database driver's own commands by collection, split into reads and writes. Held in memory
    and handed to the page a few times a second; nothing here is stored."""

    def __init__(self):
        self.lock = threading.Lock()
        self.counts = Counter()
        self.total = 0

    def started(self, event):
        name = event.command_name
        kind = "r" if name in READS else "w" if name in WRITES else None
        if not kind:
            return
        coll = event.command.get(name)
        if not isinstance(coll, str) or coll in QUIET or coll.startswith("system."):
            return
        with self.lock:
            self.counts[(coll, kind)] += 1
            self.total += 1

    def succeeded(self, event):
        pass

    def failed(self, event):
        pass

    def drain(self):
        with self.lock:
            out, self.counts = self.counts, Counter()
        merged = {}
        for (coll, kind), n in out.items():
            merged.setdefault(coll, {"r": 0, "w": 0})[kind] = n
        return merged


TAP = DbTap()


def listener():
    """The driver wants a subclass of its own listener type; made here so importing this file needs no driver."""
    from pymongo import monitoring

    class _Listener(monitoring.CommandListener):
        def started(self, event):
            TAP.started(event)

        def succeeded(self, event):
            pass

        def failed(self, event):
            pass

    return _Listener()


def stream(db, last=None, beat=0.4, stop=lambda: False, sleep=time.sleep):
    """Server-sent events: new records as they are written, and the database's activity since the last beat."""
    import json
    last = last or latest_id(db)
    yield "retry: 1500\n\n"
    while not stop():
        for ev in after(db, last):
            last = ev["id"]
            yield f"id: {ev['id']}\ndata: {json.dumps(ev)}\n\n"
        colls = TAP.drain()
        yield f"data: {json.dumps({'kind': 'db', 'colls': colls})}\n\n" if colls else ": beat\n\n"
        sleep(beat)
