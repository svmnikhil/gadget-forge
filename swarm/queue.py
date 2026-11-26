"""The swarm's work queue: items, leases, releases, attempts, epochs and the graveyard.

Every status change goes through transition(); nothing else writes `status`. Agents never call this
module directly: they submit through the swarm_* tools, and code moves the item.

A note on leases. A turn holds one item under a lease that it must renew. When the lease lapses
(no renewal, or the hard cap), the item goes back to the status it was waiting in before the turn
took it, and the stall is counted. A second stall blocks the item so a person can read its log.
"""
import hashlib
import re
import uuid
from datetime import datetime, timedelta, timezone

STATUSES = ("queued", "designed", "examined", "preflight", "building", "checking", "awaiting_director",
            "applied", "observed", "done", "reverted", "released", "blocked")
COMPLEXITY = ("hard", "standard", "routine")
SOURCES = ("plan", "gap", "check", "sentinel", "director", "handoff", "redteam", "split")
ENVIRONMENTS = ("unit", "mac", "live", "bench")
VERDICTS = ("pass", "fail", "fault")
BLOCKED_ON = ("director", "physical", "secret", "dependency", "budget")
RELEASE_REASONS = ("acceptance_test_wrong", "missing_dependency", "needs_split", "approach_dead",
                   "environment_unavailable", "out_of_budget")

# Where an item may go from each status. `blocked` returns only to the status it was blocked from.
TRANSITIONS = {
    "queued": {"designed", "released", "blocked"},
    "designed": {"examined", "queued", "released", "blocked", "checking"},   # checking: a builder's test was read and accepted
    "examined": {"preflight", "released", "blocked"},
    "preflight": {"building", "examined", "released", "blocked"},     # examined: the approach was refused
    "building": {"checking", "examined", "released", "blocked"},      # examined: the turn stalled or gave up
    "checking": {"applied", "awaiting_director", "examined", "released", "blocked", "designed"},   # designed: a hard item's test waits to be read
    "awaiting_director": {"applied", "released", "examined"},   # examined: approved, but it no longer fits what landed
    "applied": {"observed", "reverted"},
    "observed": {"done", "reverted"},
    "done": {"reverted"},
    "reverted": {"queued", "released"},
    "released": {"queued"},
    "blocked": set(),
}
# A status a turn works in, and the waiting status the item returns to when that turn's lease lapses.
WORKING = {"preflight": "examined", "building": "examined", "checking": "examined"}

RENEW_EVERY = timedelta(minutes=5)
LAPSE_AFTER = timedelta(minutes=15)
HARD_CAP = timedelta(minutes=45)
MAX_STALLS = 2


# Anything shaped like a credential. The queue is read by agents and written to backups, so one must never be in it.
SECRET_SHAPED = re.compile(r"\b(hf_[A-Za-z0-9]{16,}|sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|"
                           r"AKIA[0-9A-Z]{16}|xox[abprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{30,})")
REMOVED = "[a token was typed here and has been removed]"


def scrub(db, at=None):
    """Take anything shaped like a credential out of the queue's words. A request that was only there to hand
    over a token is closed. Returns the ids touched. Runs at every tick: cheap, and it must never be skipped."""
    out = []
    for item in db.work_items.find({"$or": [{"title": SECRET_SHAPED}, {"request": SECRET_SHAPED}]}):
        upd = {k: SECRET_SHAPED.sub(REMOVED, item[k]) for k in ("title", "request") if isinstance(item.get(k), str)}
        left = SECRET_SHAPED.sub("", item.get("request") or item.get("title") or "")
        only_a_token = len(re.sub(r"(?i)\b(here|is|the|my|hugging ?face|hf|token|api|key|this|use|for|it)\b|[^a-z]", "", left.lower())) < 12
        if only_a_token and item["status"] == "queued" and not item.get("lease"):
            upd.update({"status": "released", "release": {"reason": "director_dropped", "children": [],
                        "note": "It held a token and nothing to build. Tokens go in the field on the bench page."}})
        db.work_items.update_one({"_id": item["_id"]}, {"$set": {**upd, "updatedAt": at or now()}, "$push": {
            "decisions": _decision("code", "a token was removed from this item's words", at or now())}})
        out.append(item["_id"])
    return out


class QueueError(ValueError):
    """A change the queue refuses: an illegal transition, a bad release, a lease held by someone else."""


def now():
    return datetime.now(timezone.utc)


def _aware(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)      # mongomock returns naive datetimes


def test_hash(source):
    return hashlib.sha256(source.encode()).hexdigest()


def _get(db, item_id):
    item = db.work_items.find_one({"_id": item_id})
    if not item:
        raise QueueError(f"no work item {item_id}")
    return item


def _decision(who, what, at):
    return {"who": who, "what": what, "at": at}


def create(db, title, element, files, acceptance, complexity="standard", source="plan", source_ref=None, parent=None,
           goal_tier=None, depends_on=(), epoch=None, model=None, at=None):
    """A new item, queued. `acceptance` is {test: path, environment, expected, source: the test's text}."""
    from . import elements
    if element not in elements.ELEMENTS:
        raise QueueError(f"unknown element {element}")
    if complexity not in COMPLEXITY or source not in SOURCES:
        raise QueueError(f"bad complexity or source: {complexity}, {source}")
    if acceptance.get("environment") not in ENVIRONMENTS:
        raise QueueError(f"acceptance.environment must be one of {ENVIRONMENTS}")
    if not acceptance.get("test") or not acceptance.get("source"):
        raise QueueError("an item needs its acceptance test (path and text) before anything is built")
    if not files:
        raise QueueError("an item must name the files it may change")
    at = at or now()
    item = {"_id": "W-" + uuid.uuid4().hex[:8], "title": title, "element": element, "epoch": epoch,
            "complexity": complexity, "model": model, "source": source, "sourceRef": source_ref, "parent": parent,
            "goalTier": goal_tier, "urgency": None, "urgencyReasons": [], "dependsOn": list(depends_on),
            "files": sorted(files),
            "acceptance": {"test": acceptance["test"], "environment": acceptance["environment"],
                           "expected": acceptance.get("expected"), "source": acceptance["source"],
                           "hash": None, "examinedBy": None, "examinedAt": None},
            "status": "queued", "lease": None, "release": None, "blockedOn": None, "blockedFrom": None,
            "branch": None, "base": None, "attempts": [], "stalls": 0, "handoff": None, "evidence": [],
            "plain": None, "notice": None, "step": None, "card": None,
            "decisions": [_decision("code", "created", at)], "createdAt": at, "updatedAt": at}
    db.work_items.insert_one(item)
    _tell(db, "asked", item.get("source") or "code", item, status=item["status"], question=item.get("kind") == "question" or None)
    return item


def request(db, text, source="director", source_ref=None, epoch=None, at=None, depends_on=(), parent=None, kind=None):
    """Something to be done, in plain words, before it is an item anyone can build. The Conductor's design
    turn gives it an element, the files it may change and its acceptance test."""
    if not (text or "").strip():
        raise QueueError("a request needs words")
    if SECRET_SHAPED.search(text):
        raise QueueError("That looks like a token. It was not saved. Type it into the Hugging Face field on the bench "
                         "page instead: the queue is read by agents and is never the place for one.")
    if source not in SOURCES:
        raise QueueError(f"bad source: {source}")
    at = at or now()
    item = {"_id": "W-" + uuid.uuid4().hex[:8], "title": text.strip().splitlines()[0][:120], "request": text.strip(),
            "element": "conductor", "epoch": epoch, "complexity": "hard", "model": None, "source": source,
            "sourceRef": source_ref, "parent": parent, "goalTier": None, "urgency": None, "urgencyReasons": [],
            "dependsOn": list(depends_on), "files": [], "kind": kind,
            "acceptance": {"test": "", "environment": "unit", "expected": None, "source": "", "hash": None,
                           "examinedBy": None, "examinedAt": None},
            "status": "queued", "lease": None, "release": None, "blockedOn": None, "blockedFrom": None,
            "branch": None, "base": None, "attempts": [], "stalls": 0, "handoff": None, "evidence": [],
            "plain": None, "notice": None, "step": None, "card": None,
            "decisions": [_decision(source if source == "director" else "code", "requested", at)],
            "createdAt": at, "updatedAt": at}
    db.work_items.insert_one(item)
    _tell(db, "asked", item.get("source") or "code", item, status=item["status"], question=item.get("kind") == "question" or None)
    return item


def design(db, item_id, title, element, files, acceptance, complexity, depends_on=None, at=None, plain=None,
           notice=None, step=None):
    """The Conductor's design for a queued item: what it is, whose it is, what it may change, how it is judged."""
    from . import elements
    item = _get(db, item_id)
    if item["status"] != "queued":
        raise QueueError(f"{item_id}: only a queued item can be designed (it is {item['status']})")
    if element not in elements.ELEMENTS or complexity not in COMPLEXITY:
        raise QueueError(f"bad element or complexity: {element}, {complexity}")
    if acceptance.get("environment") not in ENVIRONMENTS:
        raise QueueError(f"acceptance.environment must be one of {ENVIRONMENTS}")
    if not files or not acceptance.get("test") or not acceptance.get("source"):
        raise QueueError("a design needs the files it may change and its acceptance test (path and text)")
    acc = {"test": acceptance["test"], "environment": acceptance["environment"], "expected": acceptance.get("expected"),
           "source": acceptance["source"], "hash": None, "examinedBy": None, "examinedAt": None}
    return transition(db, item_id, "designed", who="agent", what="designed by the conductor", at=at, title=title,
                      element=element, files=sorted(files), acceptance=acc, complexity=complexity, plain=plain,
                      notice=notice, step=step if step is not None else item.get("step"),
                      dependsOn=list(item.get("dependsOn", []) if depends_on is None else depends_on), lease=None)


def _tell(db, kind, who, item, **facts):
    """One line for the live feed (swarm/events.py). Ids, statuses and element names only."""
    from . import events
    events.emit(db, kind, who, to=item.get("element"), item=item.get("_id"), **facts)


def transition(db, item_id, to, who="code", what=None, at=None, **fields):
    """The only way an item's status changes. Refuses anything TRANSITIONS does not allow."""
    item = _get(db, item_id)
    if to not in STATUSES:
        raise QueueError(f"unknown status {to}")
    if to not in TRANSITIONS[item["status"]]:
        raise QueueError(f"{item_id}: {item['status']} -> {to} is not allowed")
    at = at or now()
    upd = {"status": to, "updatedAt": at, **fields}
    db.work_items.update_one({"_id": item_id}, {"$set": upd, "$push": {
        "decisions": _decision(who, what or f"{item['status']} -> {to}", at)}})
    _tell(db, "moved", who, item, status=to, was=item["status"], commit=(fields.get("applyCommit") or fields.get("revertCommit") or "")[:7] or None, on=fields.get("blockedOn"))
    return _get(db, item_id)


def spec(db, item_id, title, element, files, complexity, done_when, test, at=None, plain=None, notice=None, step=None,
         depends_on=None):
    """The Conductor's short spec for a queued item: what it is, whose it is, what it may change, and when it is
    done, in a sentence. No test: the builder writes its own, at `test`, and code freezes it at the handoff
    (decided 2026-11-26). The item is ready to build at once."""
    from . import elements
    item = _get(db, item_id)
    if item["status"] != "queued":
        raise QueueError(f"{item_id}: only a queued item can be given a spec (it is {item['status']})")
    if element not in elements.ELEMENTS or complexity not in COMPLEXITY:
        raise QueueError(f"bad element or complexity: {element}, {complexity}")
    if not files or len(str(done_when or "").strip()) < 20:
        raise QueueError("a spec needs the files it may change and when it is done, in a sentence")
    acc = {"test": test, "environment": "unit", "expected": str(done_when).strip()[:600], "source": "", "hash": None,
           "examinedBy": None, "examinedAt": None}
    transition(db, item_id, "designed", who="agent", what="spec from the conductor", at=at, title=title,
               element=element, files=sorted(files), acceptance=acc, complexity=complexity, plain=plain, notice=notice,
               step=step if step is not None else item.get("step"), testBy="builder", testRead=False,
               dependsOn=list(item.get("dependsOn", []) if depends_on is None else depends_on), lease=None)
    return transition(db, item_id, "examined", who="code", what="ready to build: the builder writes its own test", at=at)


def mark_examined(db, item_id, examiner, at=None):
    """The Examiner accepted the acceptance test: freeze it. Any later difference fails the scope check."""
    item = _get(db, item_id)
    at = at or now()
    acc = {**item["acceptance"], "hash": test_hash(item["acceptance"]["source"]), "examinedBy": examiner,
           "examinedAt": at}
    return transition(db, item_id, "examined", who="agent", what=f"acceptance test frozen by {examiner}", at=at,
                      acceptance=acc)


def acceptance_intact(item):
    acc = item["acceptance"]
    return bool(acc.get("hash")) and test_hash(acc["source"]) == acc["hash"]


# -- blocking -------------------------------------------------------------------------------------------

def block(db, item_id, on, note, at=None):
    item = _get(db, item_id)
    if on not in BLOCKED_ON:
        raise QueueError(f"blockedOn must be one of {BLOCKED_ON}")
    if "blocked" not in TRANSITIONS[item["status"]]:
        raise QueueError(f"{item_id}: {item['status']} cannot be blocked")
    return transition(db, item_id, "blocked", what=f"blocked on {on}: {note}", at=at, blockedOn=on,
                      blockedFrom=item["status"], lease=None)


def unblock(db, item_id, who, note, at=None):
    item = _get(db, item_id)
    if item["status"] != "blocked":
        raise QueueError(f"{item_id} is not blocked")
    at = at or now()
    back = WORKING.get(item["blockedFrom"], item["blockedFrom"])
    upd = {"status": back, "blockedOn": None, "blockedFrom": None, "stalls": 0, "updatedAt": at, "card": None,
           "cardTries": 0}
    if item.get("blockedOn") == "dependency":
        alive = {i["_id"] for i in db.work_items.find({"status": {"$nin": list(DEAD)}}, {"_id": 1})}
        upd["dependsOn"] = [d for d in item.get("dependsOn", []) if d in alive]
    if item.get("kind") == "question":
        if not (note or "").strip():
            raise QueueError("a question needs an answer")
        upd.update({"request": f"{item['request']}\n\nThe director's answer ({at:%Y-%m-%d}): {note.strip()}",
                    "kind": None, "answeredAt": at})
    db.work_items.update_one({"_id": item_id}, {"$set": upd,
                                               "$push": {"decisions": _decision(who, f"unblocked: {note}", at)}})
    _tell(db, "moved", who, item, status=back, was="blocked")
    return _get(db, item_id)


# -- leases ---------------------------------------------------------------------------------------------

def take(db, item_id, holder, to=None, at=None):
    """Start a turn on an item under a lease. One holder at a time. A build turn moves the item into a
    working status (`to`); a design or examine turn leases it where it stands (`to` left out)."""
    item = _get(db, item_id)
    if item.get("lease"):
        raise QueueError(f"{item_id} is already leased by {item['lease']['holder']}")
    at = at or now()
    lease = {"holder": holder, "takenAt": at, "renewedAt": at, "cap": at + HARD_CAP}
    if to is None:
        if item["status"] not in ("queued", "designed", "examined", "awaiting_director", "blocked"):
            raise QueueError(f"{item_id}: {item['status']} is not waiting for a turn")
        db.work_items.update_one({"_id": item_id}, {"$set": {"lease": lease, "updatedAt": at},
                                                   "$push": {"decisions": _decision("code", f"taken by {holder}", at)}})
        return _get(db, item_id)
    if to not in WORKING:
        raise QueueError(f"{to} is not a status a turn works in")
    return transition(db, item_id, to, what=f"taken by {holder}", at=at, lease=lease)


def renew(db, item_id, holder, at=None):
    """The heartbeat. Refused after the hard cap, and for anyone but the holder."""
    item = _get(db, item_id)
    lease = item.get("lease")
    at = at or now()
    if not lease or lease["holder"] != holder:
        raise QueueError(f"{item_id} is not leased by {holder}")
    if at >= _aware(lease["cap"]):
        raise QueueError(f"{item_id}: the lease reached its hard cap")
    db.work_items.update_one({"_id": item_id}, {"$set": {"lease.renewedAt": at}})
    return _get(db, item_id)


def give_back(db, item_id, holder):
    """The turn ended in the normal way: drop the lease. The status change is a separate transition."""
    item = _get(db, item_id)
    if not item.get("lease") or item["lease"]["holder"] != holder:
        raise QueueError(f"{item_id} is not leased by {holder}")
    db.work_items.update_one({"_id": item_id}, {"$set": {"lease": None}})


def lapsed(item, at):
    lease = item.get("lease")
    return bool(lease) and (at - _aware(lease["renewedAt"]) >= LAPSE_AFTER or at >= _aware(lease["cap"]))


def _lapse(db, item, at, why="lease lapsed"):
    stalls = item.get("stalls", 0) + 1
    holder = (item.get("lease") or {}).get("holder")
    if item["status"] in ("awaiting_director", "blocked"):
        # A turn that was only writing the director's card: let go, change nothing else about the item.
        db.work_items.update_one({"_id": item["_id"]}, {"$set": {"lease": None}, "$inc": {"cardTries": 1}})
        return "returned"
    if stalls >= MAX_STALLS:
        transition(db, item["_id"], "blocked", what=f"stalled {stalls} times (last holder {holder}); read the log",
                   at=at, blockedOn="director", blockedFrom=item["status"], lease=None, stalls=stalls)
        return "blocked"
    if item["status"] in WORKING:
        transition(db, item["_id"], WORKING[item["status"]], what=f"{why} (holder {holder})", at=at, lease=None,
                   stalls=stalls)
    else:                                     # leased where it stood (a design or examine turn): just let go
        db.work_items.update_one({"_id": item["_id"]}, {"$set": {"lease": None, "stalls": stalls, "updatedAt": at},
                                 "$push": {"decisions": _decision("code", f"{why} (holder {holder})", at)}})
    return "returned"


def stall(db, item_id, why, at=None):
    """A turn ended without doing its job (no output, no submission, killed at the cap): count it as a stall now,
    without waiting for the lease to lapse. Returns 'returned' or 'blocked'."""
    return _lapse(db, _get(db, item_id), at or now(), why)


def reap(db, at=None):
    """Return every item whose lease lapsed to its waiting status; block it on the second stall.
    Returns [(item id, 'returned' | 'blocked')]."""
    at = at or now()
    return [(item["_id"], _lapse(db, item, at)) for item in list(db.work_items.find({"lease": {"$ne": None}}))
            if lapsed(item, at)]


# -- attempts -------------------------------------------------------------------------------------------

def record_attempt(db, item_id, approach, model, verdict, fast_scores=None, log_ref=None, unavailable=(), at=None):
    """What a build turn tried and what the cascade said. A fault, or a check that could not run in this
    environment, is recorded but never counts against the item."""
    if verdict not in VERDICTS:
        raise QueueError(f"verdict must be one of {VERDICTS}")
    counts = verdict == "fail" and not unavailable
    db.work_items.update_one({"_id": item_id}, {"$push": {"attempts": {
        "approach": approach, "model": model, "verdict": verdict, "fastScores": fast_scores, "logRef": log_ref,
        "unavailable": list(unavailable), "counts": counts, "at": at or now()}}})
    return _get(db, item_id)


def failures(item):
    return sum(1 for a in item.get("attempts", []) if a.get("counts"))


# -- release --------------------------------------------------------------------------------------------

def release(db, item_id, reason, note, who="agent", children=None, graveyard=None, at=None):
    """Give an item up for one of the fixed reasons.
    approach_dead needs `graveyard` = {approach, whyItFailed, evidence}; needs_split needs two to four
    `children`, each the keyword arguments of create(). Returns (item, [child ids])."""
    item = _get(db, item_id)
    if reason not in RELEASE_REASONS:
        raise QueueError(f"release reason must be one of {RELEASE_REASONS}")
    if not (note or "").strip():
        raise QueueError("a release needs a note saying what was found")
    if "released" not in TRANSITIONS[item["status"]]:
        raise QueueError(f"{item_id}: {item['status']} cannot be released")
    if reason == "approach_dead":
        if not graveyard or not all((graveyard.get(k) or "") for k in ("approach", "whyItFailed", "evidence")):
            raise QueueError("approach_dead must record the approach, why it failed and the evidence")
    if reason == "needs_split" and not (children and 2 <= len(children) <= 4):
        raise QueueError("needs_split must carry two to four child items")
    at = at or now()
    child_ids = []
    if reason == "needs_split":
        for c in children:
            child = create(db, **{"source": "split", "parent": item_id, "epoch": item.get("epoch"), "at": at, **c})
            child_ids.append(child["_id"])
    if reason == "approach_dead":
        bury(db, item["element"], graveyard["approach"], graveyard["whyItFailed"], graveyard["evidence"],
             applies_to=[item_id], at=at)
    out = transition(db, item_id, "released", who=who, what=f"released: {reason}", at=at, lease=None,
                     release={"reason": reason, "note": note, "children": child_ids})
    return out, child_ids


# -- graveyard and epochs -------------------------------------------------------------------------------

def bury(db, element, approach, why, evidence, applies_to=(), at=None):
    doc = {"_id": "G-" + uuid.uuid4().hex[:8], "element": element, "approach": approach, "whyItFailed": why,
           "evidence": evidence, "appliesTo": list(applies_to), "at": at or now()}
    db.graveyard.insert_one(doc)
    return doc


def graveyard_for(db, element, item_id=None):
    q = {"$or": [{"element": element}] + ([{"appliesTo": item_id}] if item_id else [])}
    return list(db.graveyard.find(q).sort("at", 1))


def open_epoch(db, hypothesis, target, items=(), at=None):
    doc = {"_id": "E-" + uuid.uuid4().hex[:8], "startTag": None, "endTag": None, "hypothesis": hypothesis,
           "target": target, "items": list(items), "before": None, "after": None, "verdict": None, "undone": False,
           "openedAt": at or now()}
    db.epochs.insert_one(doc)
    return doc


def next_ready(db):
    """Items a turn could pick up now, oldest first: waiting, not leased, with every dependency done."""
    done = {i["_id"] for i in db.work_items.find({"status": "done"}, {"_id": 1})}
    waiting = db.work_items.find({"status": {"$in": ["queued", "designed", "examined"]}, "lease": None})
    return [i for i in sorted(waiting, key=lambda i: i["createdAt"]) if set(i.get("dependsOn", [])) <= done]


DEAD = ("released", "reverted")
IN_FLIGHT = ("queued", "designed", "examined", "preflight", "building", "checking")


def question(db, text, then, source="plan", source_ref=None, parent=None, at=None, card=None):
    """Something only the director can decide. It waits under 'Needs you'; the answer is added to the request
    and the item joins the queue for the Conductor to design."""
    item = request(db, f"{then.strip()}\n\nQuestion for the director: {text.strip()}", source=source,
                   source_ref=source_ref, parent=parent, kind="question", at=at)
    db.work_items.update_one({"_id": item["_id"]}, {"$set": {"title": text.strip().splitlines()[0][:120], "card": card}})
    return block(db, item["_id"], "director", text.strip()[:400], at=at)


def drop(db, item_id, who, note, at=None):
    """The director gives up on a blocked item. It is closed, and says who closed it and why."""
    item = _get(db, item_id)
    if item["status"] != "blocked":
        raise QueueError(f"{item_id} is not blocked")
    at = at or now()
    db.work_items.update_one({"_id": item_id}, {"$set": {
        "status": "released", "blockedOn": None, "blockedFrom": None, "lease": None, "updatedAt": at,
        "release": {"reason": "director_dropped", "note": note or "dropped by the director", "children": []}},
        "$push": {"decisions": _decision(who, f"dropped: {note or 'no reason given'}"[:400], at)}})
    return _get(db, item_id)


def needs_card(db):
    """Items waiting on the director that have no plain-words card yet, oldest first. Two tries each; after that
    the page shows what code knows and the item's own words."""
    out = []
    for i in db.work_items.find({"status": {"$in": ["awaiting_director", "blocked"]}, "lease": None}).sort("updatedAt", 1):
        ask = i["status"] == "awaiting_director" or (i.get("kind") == "question" and i.get("blockedOn") == "director")
        if ask and not i.get("card") and i.get("cardTries", 0) < 2 and not i.get("held"):   # a held change gets no card
            out.append(i)
    return out


def catchup_item(db, at=None):
    """A turn for the Conductor to say, in one plain sentence each, what the landed items without one changed.
    None when there is nothing to say or one is already waiting."""
    if db.work_items.find_one({"kind": "catchup", "status": "queued"}):
        return None
    missing = db.work_items.count_documents({"status": {"$in": ["applied", "observed", "done"]}, "plain": None})
    tried = db.work_items.count_documents({"kind": "catchup"})
    if not missing or tried >= 3:
        return None
    return request(db, "Say what each landed item changed, in one plain sentence each, for the director's brief.",
                   source="plan", kind="catchup", at=at)


def requeue(db, item_id, who, note, depends_on=None, at=None):
    """Put a released or reverted item back in the queue, as a request again, with what was learned."""
    item = _get(db, item_id)
    if item["status"] not in DEAD:
        raise QueueError(f"{item_id} is {item['status']}; only a released or reverted item can be requeued")
    fields = {"release": None, "lease": None, "stalls": 0, "revived": item.get("revived", 0) + 1}
    if depends_on is not None:
        fields["dependsOn"] = list(depends_on)
    if item["acceptance"].get("hash") is None:          # never examined: it is still a request
        fields["element"] = "conductor"
    return transition(db, item_id, "queued", who=who, what=f"requeued: {note}"[:400], at=at, **fields)


def tend(db, at=None):
    """Housekeeping the queue does for itself, every tick. Returns [(item id, what happened)].
    - An item released as missing_dependency is tried again, once, when the siblings asked for before it have
      landed; until then it waits on the ones that have not.
    - An item waiting on something that is dead cannot ever start: it is put to the director."""
    out = [(i, "scrubbed") for i in scrub(db, at)]
    for item_id in [i["_id"] for i in db.work_items.find().sort("createdAt", 1)]:
        items = {i["_id"]: i for i in db.work_items.find()}       # read again: an earlier step may have moved things
        item = items[item_id]
        if item["status"] == "released" and (item.get("release") or {}).get("reason") == "missing_dependency" \
                and item.get("parent") and not item.get("revived"):
            # The order the parent gave its children is the order they were asked for.
            order = ((items.get(item["parent"]) or {}).get("release") or {}).get("children") or []
            if item_id not in order:
                continue
            earlier = [items[s] for s in order[:order.index(item_id)] if s in items]
            if earlier and all(s["status"] not in DEAD for s in earlier) and any(s["status"] == "done" for s in earlier):
                requeue(db, item_id, "code", "what it was waiting for has landed or is on its way",
                        depends_on=[s["_id"] for s in earlier if s["status"] != "done"], at=at)
                out.append((item_id, "requeued"))
        elif item["status"] in ("queued", "designed", "examined") and not item.get("lease"):
            dead = [d for d in item.get("dependsOn", []) if d in items and items[d]["status"] in DEAD]
            if dead:
                block(db, item_id, "dependency", f"it waits on {', '.join(dead)}, which did not land", at=at)
                out.append((item_id, "blocked"))
    return out


def may_plan(db):
    """(ok, why not). Whether the Conductor should be given a planning turn now: only when nothing is waiting or
    being worked on, and only if the last plan led to something landing or a question has since been answered.
    A plan that produced nothing is not asked for again until the director adds something."""
    items = list(db.work_items.find())
    if next_ready(db) or any(i.get("lease") or i["status"] in WORKING for i in items):
        return False, "work is still in the queue"      # items waiting behind the director do not hold planning up
    plans = sorted((i for i in items if i.get("kind") == "plan"), key=lambda i: i["createdAt"])
    if not plans:
        return True, ""
    last = plans[-1]
    if any(i["status"] == "done" and i["updatedAt"] > last["createdAt"] for i in items):
        return True, ""
    return False, "the last plan has not led to anything landing yet; add a request or answer a question"


def plan_item(db, at=None):
    return request(db, "Plan the next work. Read swarm/plan/roadmap.md and what has landed, and hand back the next "
                       "few requests in order, with any question only the director can answer.",
                   source="plan", kind="plan", at=at)
