"""Read models for the Swarm page. Plain data from the queue; nothing here changes anything."""
from . import director, queue, urgency

WAITING = ("queued", "designed", "examined")
WORKING = ("preflight", "building", "checking")
LANDED = ("applied", "observed", "done")
BLOCK_NEEDS = {"director": "A decision from you", "physical": "Something done by hand (a print, the bench, a part)",
               "secret": "A token typed into Gadget Forge", "dependency": "Something that does not exist yet",
               "budget": "More of the plan's allowance"}


def word(item):
    """One plain word for where the work stands: checked, unchecked, refuted or dead."""
    last = item.get("lastCheck") or {}
    if item["status"] == "reverted" or last.get("verdict") == "fail":
        return "refuted"
    if item["status"] == "released":
        return "dead"
    if last.get("verdict") == "pass" and not last.get("unavailable"):
        return "checked"
    return "unchecked"


def confirmed_by_hand(item):
    """Checked by code and confirmed by a print or the bench are two different things and are never merged."""
    return any(e.get("kind") in ("bench", "print") for e in item.get("evidence", []))


def row(item):
    return {"id": item["_id"], "title": item["title"], "element": item["element"], "status": item["status"],
            "complexity": item.get("complexity"), "model": item.get("model"), "urgency": item.get("urgency"),
            "word": word(item), "confirmedByHand": confirmed_by_hand(item), "failures": queue.failures(item),
            "stalls": item.get("stalls", 0), "blockedOn": item.get("blockedOn"), "updatedAt": item.get("updatedAt"),
            "waitsFor": item.get("dependsOn", []), "canRequeue": item["status"] in queue.DEAD,
            "plain": item.get("plain"),
            "appliedBy": next((d["who"] for d in item.get("decisions", []) if d["what"].startswith("merged into")), None),
            "canUndo": item["status"] in LANDED and bool(item.get("applyCommit"))}


def ask(item):
    """What the director is being asked, said exactly: what is needed, what changed, why it is being asked,
    what proves it and what is not proven."""
    last, hand = item.get("lastCheck") or {}, item.get("handoff") or {}
    if item["status"] == "awaiting_director":
        need = "Approve or reject this change. It passed what could be checked here and was not applied."
        why = item.get("urgencyReasons") or []
    else:
        need = "Your answer. It is added to the request and the Conductor designs the work from it." \
            if item.get("kind") == "question" else BLOCK_NEEDS.get(item.get("blockedOn"), "A look from you")
        why = [d["what"] for d in item.get("decisions", [])[-1:]]
    not_proven = [f"{u.split(':')[0]} test needs {u.split(':')[1]}; it was not run" for u in last.get("unavailable", [])]
    if not confirmed_by_hand(item):
        not_proven.append("not confirmed by a print or the bench")
    not_proven += [hand[k] for k in ("concerns", "deviations") if hand.get(k) and hand[k].lower() not in ("none", "no", "n/a")]
    return {**row(item), "need": need, "changed": item.get("files", []), "why": why,
            "proves": [last["summary"]] if last.get("summary") else [], "notProven": not_proven,
            "result": hand.get("result"), "canApprove": item["status"] == "awaiting_director",
            "isQuestion": item.get("kind") == "question", "request": item.get("request"),
            "canUnblock": item["status"] == "blocked"}


STUCK = {
    "dependency": ("It was waiting for a step that was dropped.", "Continue without that step", "Drop this too"),
    "director": ("It failed or stalled too many times to keep trying on its own.", "Try again", "Drop it"),
    "secret": ("It needs your token. Type it into the field on the bench page.", "I have typed it in", "Drop it"),
    "physical": ("It needs something done by hand: a print, the bench or a part.", "It is done", "Drop it"),
    "budget": ("It ran out of the plan's allowance.", "Try again", "Drop it"),
}


def needs_dropped_step(db, item):
    """A stuck item that was told to continue and came straight back asking for the same dropped step. Returns
    {id, text, times} for that step, or None. Continuing again would only spend another turn."""
    if item.get("blockedOn") != "dependency":
        return None
    said = [d["what"] for d in item.get("decisions", [])]
    times = sum(1 for n, w in enumerate(said) if w.startswith("unblocked") and any(x.startswith("waits for") for x in said[n:]))
    dead = [d for d in item.get("dependsOn", []) if (db.work_items.find_one({"_id": d}) or {}).get("status") in queue.DEAD]
    if not times or not dead:
        return None
    dep = db.work_items.find_one({"_id": dead[0]})
    return {"id": dep["_id"], "text": dep.get("plain") or dep["title"], "times": times}


def _approved(item):
    from . import apply
    return apply.approved(item)


def came_back(item):
    """Why a change the director approved is not in the code, when that is so, in plain words."""
    for d in reversed(item.get("decisions", [])):
        if d["what"].startswith("approved, but not merged"):
            return "You approved an earlier version. It no longer fitted what had landed, so it was rebuilt."
        if d["who"] == "director":
            return None
    return None


def decision(item):
    """A decision for the director: the Examiner's plain-words card when there is one, and beside it what code
    knows. With no card yet, the item's own words stand in and the page says so."""
    card, is_question = item.get("card"), item.get("kind") == "question"
    then = (item.get("request") or "").split("\n\nQuestion for the director:")[0] if is_question else None
    return {"id": item["_id"], "kind": "question" if is_question else "change", "element": item["element"],
            "headline": (card or {}).get("headline") or item.get("plain") or item["title"], "card": card,
            "cardPending": not card and item.get("cardTries", 0) < 2, "then": then,
            "facts": None if is_question else director.facts(item), "since": item.get("updatedAt"),
            "approved": (not is_question) and _approved(item), "cameBack": came_back(item), "detail": ask(item)}


def stuck(item):
    said, go, stop = STUCK.get(item.get("blockedOn"), STUCK["director"])
    last = (item.get("decisions") or [{}])[-1].get("what", "")
    return {"id": item["_id"], "headline": item.get("plain") or item["title"], "why": said, "go": go, "stop": stop,
            "blockedOn": item.get("blockedOn"), "since": item.get("updatedAt"), "detail": last[:300]}


def overview(db, status=None):
    items = list(db.work_items.find().sort("createdAt", -1).limit(300))
    needs = [ask(i) for i in items if i["status"] in ("awaiting_director", "blocked")]
    groups = {"waiting": WAITING, "working": WORKING, "landed": LANDED, "closed": ("reverted", "released")}
    hidden = ("needs_split", "planned", "caught_up")   # a split or a plan lives on in its children; not dead work
    items = [i for i in items if (i.get("release") or {}).get("reason") not in hidden]
    epoch = db.epochs.find_one({"verdict": None}, sort=[("openedAt", -1)])
    from . import epoch as _epoch
    asks = sorted((i for i in items if (i["status"] == "awaiting_director" and not i.get("held"))
                   or (i["status"] == "blocked" and i.get("kind") == "question")), key=lambda i: i["updatedAt"])
    return {"status": status or {}, "needsYou": needs, "brief": director.brief(db),
            "decisions": [decision(i) for i in asks],
            "stuck": [_stuck(db, i) for i in items if i["status"] == "blocked" and i.get("kind") != "question"],
            "queue": {name: [row(i) for i in items if i["status"] in sts] for name, sts in groups.items()},
            "epoch": _epoch.view(db),
            "turns": list(db.swarm_turns.find().sort("startedAt", -1).limit(12)),
            "brakes": urgency.braked(db),
            "counters": list(db.swarm_counters.find())}


def _stuck(db, item):
    out = stuck(item)
    needs = needs_dropped_step(db, item)
    if needs:
        out.update({"needs": needs["id"], "go": "Bring that step back", "stop": "Drop this too",
                    "why": f"It cannot be done unless this is done first, and you dropped it: {needs['text'][:160]} "
                           f"Continuing without it was tried {needs['times']} time{'s' if needs['times'] != 1 else ''}; "
                           "each time it asked for that step again."})
    return out


def detail(db, item_id):
    item = db.work_items.find_one({"_id": item_id})
    if not item:
        return None
    return {"item": item, "ask": ask(item), "turns": list(db.swarm_turns.find({"item": item_id}).sort("startedAt", 1)),
            "graveyard": queue.graveyard_for(db, item["element"], item_id)}
