"""An epoch is a real thing: it has a start that code marks, an end that code decides, and three decisions that
are the director's.

Start   code records the commit the main checkout is on and measures the scorecard.
End     the target steps have all landed, or the turn budget or the cost budget is spent. Code measures the
        scorecard again, says what it recommends, and pauses the swarm.
Then    the director keeps or undoes the epoch, says yes or no to the changes held for him (changes to the
        swarm's own judge, built and checked but not merged), and names the next target.

Tripwires stand in for approving each change: the swarm pauses itself, and says why, when two changes have been
undone in the epoch, when a scorecard row has fallen since the epoch began, or when the tests fail on the main
checkout. Nothing here is decided by an agent.
"""
import subprocess
import uuid
from pathlib import Path

from . import events, queue, scorecard

ROOT = Path(__file__).resolve().parent.parent
TURN_BUDGET = 120
COST_BUDGET = 60.0
UNDONE_LIMIT = 2


class EpochError(queue.QueueError):
    pass


def _head(repo):
    r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(repo or ROOT), capture_output=True, text=True)
    return r.stdout.strip() or None


def current(db):
    """The epoch that is running, or has ended and waits for the director. None between epochs."""
    return db.epochs.find_one({"verdict": None, "turnBudget": {"$exists": True}}, sort=[("openedAt", -1)])


def open(db, target, steps=(), turn_budget=TURN_BUDGET, cost_budget=COST_BUDGET, repo=None, at=None):
    """Mark the start. Refuses while another epoch is open: one at a time."""
    if not str(target or "").strip():
        raise EpochError("an epoch needs a target, in a sentence")
    if current(db):
        raise EpochError("an epoch is already open; end it and decide on it first")
    at = at or queue.now()
    before = scorecard.store(db, scorecard.measure(db, at=at), "epoch start")
    doc = {"_id": "E-" + uuid.uuid4().hex[:8], "startTag": None, "endTag": None, "hypothesis": str(target).strip(),
           "target": str(target).strip(), "items": [], "before": _card(before), "after": None, "verdict": None,
           "undone": False, "openedAt": at, "startCommit": _head(repo), "steps": [int(s) for s in steps],
           "turnBudget": int(turn_budget), "costBudget": float(cost_budget), "endedAt": None, "endReason": None,
           "endCommit": None, "recommend": None, "held": None}
    db.epochs.insert_one(doc)
    events.emit(db, "epoch_started", "supervisor", to="roadmap", epoch=doc["_id"], steps=len(doc["steps"]))
    return doc


def _card(card):
    return {"at": card["at"], "rows": card["rows"]}


def used(db, epoch, at=None):
    """Turns and cost since the epoch began, counted from the turn log."""
    turns = [t for t in db.swarm_turns.find({"startedAt": {"$gte": epoch["openedAt"]}}) if t.get("endedAt")]
    return {"turns": len(turns), "cost": round(sum(t.get("costEstimateUsd") or 0 for t in turns), 2)}


def items_of(db, epoch):
    """What landed in this epoch and is still in the code, oldest first."""
    return sorted((i for i in db.work_items.find({"status": {"$in": list(scorecard.LANDED)}, "applyCommit": {"$ne": None}})
                   if queue._aware(i["updatedAt"]) >= queue._aware(epoch["openedAt"])), key=lambda i: i["updatedAt"])


def held(db, epoch=None):
    """Changes to the swarm's own judge, built and checked, waiting for one yes or no at the end of the epoch."""
    q = {"status": "awaiting_director", "held": {"$ne": None}}
    if epoch:
        q["held"] = epoch["_id"]
    return list(db.work_items.find(q).sort("updatedAt", 1))


def steps_state(db, epoch):
    from . import director
    state = {st["n"]: st["state"] for s in director.brief(db)["roadmap"] for st in s["steps"]}
    return {n: state.get(n, "not started") for n in epoch.get("steps") or []}


def should_end(db, epoch):
    """Why the epoch is over, or None."""
    if epoch.get("endedAt"):
        return None
    u = used(db, epoch)
    steps = steps_state(db, epoch)
    if steps and all(s == "landed" for s in steps.values()):
        return "every target step has landed"
    if u["turns"] >= epoch["turnBudget"]:
        return f"its {epoch['turnBudget']} turns are used"
    if u["cost"] >= epoch["costBudget"]:
        return f"its budget of about ${epoch['costBudget']:.0f} is spent"
    return None


def end(db, epoch, reason, repo=None, at=None):
    """Measure again, recommend, and wait for the director."""
    at = at or queue.now()
    after = scorecard.store(db, scorecard.measure(db, at=at), "epoch end")
    rows = scorecard.compare(epoch["before"], after)
    db.epochs.update_one({"_id": epoch["_id"]}, {"$set": {
        "after": _card(after), "endedAt": at, "endReason": reason, "endCommit": _head(repo),
        "recommend": scorecard.recommend(rows), "items": [i["_id"] for i in items_of(db, epoch)]}})
    events.emit(db, "epoch_ended", "supervisor", to="you", epoch=epoch["_id"], why=reason)
    return db.epochs.find_one({"_id": epoch["_id"]})


def tripwire(db, epoch, repo=None, suite=None):
    """Why the swarm should pause itself now, or None. `suite` is a callable that runs the tests on the main
    checkout and returns the number that failed; it is only asked when the checkout has moved by hand."""
    if not epoch or epoch.get("endedAt"):
        return None
    undone = [i for i in db.work_items.find({"status": "reverted"})
              if queue._aware(i["updatedAt"]) >= queue._aware(epoch["openedAt"])]
    if len(undone) >= UNDONE_LIMIT:
        return f"{len(undone)} changes have been undone in this epoch"
    now = scorecard.measure(db)
    worse = [r["label"] for r in scorecard.compare(epoch["before"], now) if r["verdict"] == "worse"
             and next(x for x in now["rows"] if x["key"] == r["key"])["den"] >= 5]
    if worse:
        return "a scorecard row has fallen since the epoch began: " + ", ".join(worse)
    head = _head(repo)
    if suite and head and head != epoch.get("suiteCheckedAt"):
        db.epochs.update_one({"_id": epoch["_id"]}, {"$set": {"suiteCheckedAt": head}})
        if by_hand(repo, head):
            failed = suite()
            if failed:
                return f"{failed} tests fail on the main checkout after a change made by hand"
    return None


def by_hand(repo, head):
    r = subprocess.run(["git", "log", "-1", "--format=%an", head], cwd=str(repo or ROOT), capture_output=True, text=True)
    return bool(r.stdout.strip()) and "swarm" not in r.stdout.lower()


def view(db):
    """What the Swarm page shows about the epoch. Plain values; nothing an agent wrote."""
    e = current(db)
    if not e:
        return None
    rows = scorecard.compare(e["before"], e["after"] or scorecard.measure(db))
    for r in rows:
        r["beforeText"], r["afterText"] = scorecard.plain(r["before"], r["key"]), scorecard.plain(r["after"], r["key"])
    steps = steps_state(db, e)
    return {"id": e["_id"], "target": e["target"], "hypothesis": e["hypothesis"], "openedAt": e["openedAt"],
            "ended": bool(e.get("endedAt")), "endReason": e.get("endReason"), "recommend": e.get("recommend"),
            "used": used(db, e), "turnBudget": e["turnBudget"], "costBudget": e["costBudget"],
            "steps": [{"n": n, "state": s} for n, s in steps.items()], "rows": rows,
            "landed": [{"id": i["_id"], "text": i.get("plain") or i["title"]} for i in items_of(db, e)],
            "held": [{"id": i["_id"], "text": i.get("plain") or i["title"],
                      "why": [r.split(": ", 1)[-1] for r in i.get("urgencyReasons", [])][:3]} for i in held(db, e)],
            "heldDecided": e.get("held")}


def decide(db, epoch_id, keep, undo=None, at=None):
    """The director keeps the epoch, or undoes it. `undo(item)` reverts one landed item; undoing an epoch is those
    reverts, newest first, so the history is kept and each can itself be undone."""
    e = db.epochs.find_one({"_id": epoch_id})
    if not e or not e.get("endedAt") or e.get("verdict"):
        raise EpochError("that epoch has not ended, or has been decided already")
    if held(db, e) and not e.get("held"):
        raise EpochError("say yes or no to the held changes first")
    failed = []
    if not keep:
        if not undo:
            raise EpochError("nothing was given to undo the epoch with")
        for item in reversed(items_of(db, e)):
            try:
                undo(item)
            except Exception as err:
                failed.append(f"{item['_id']}: {err}")
    db.epochs.update_one({"_id": epoch_id}, {"$set": {"verdict": "kept" if keep else "undone", "undone": not keep,
                                                     "decidedAt": at or queue.now(), "undoFailed": failed}})
    events.emit(db, "epoch_decided", "you", to="roadmap", epoch=epoch_id, what="kept" if keep else "undone")
    return db.epochs.find_one({"_id": epoch_id})


def decide_held(db, epoch_id, yes, approve, reject, note=""):
    """One yes or no for every held change. Yes records an approval on each (code then merges them, re-checked,
    as for any approved change); no sends each back with the reason."""
    e = db.epochs.find_one({"_id": epoch_id})
    if not e or not e.get("endedAt"):
        raise EpochError("held changes are decided when the epoch has ended")
    batch = held(db, e)
    if not yes and not str(note).strip():
        raise EpochError("say why not, so the next attempt knows")
    for item in batch:
        (approve(item["_id"]) if yes else reject(item["_id"], note))
    db.epochs.update_one({"_id": epoch_id}, {"$set": {"held": {"yes": bool(yes), "count": len(batch)}}})
    return len(batch)
