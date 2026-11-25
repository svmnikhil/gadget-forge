"""Read models for the Swarm page. Plain data from the queue; nothing here changes anything."""
from . import queue, urgency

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


def overview(db, status=None):
    items = list(db.work_items.find().sort("createdAt", -1).limit(300))
    needs = [ask(i) for i in items if i["status"] in ("awaiting_director", "blocked")]
    groups = {"waiting": WAITING, "working": WORKING, "landed": LANDED, "closed": ("reverted", "released")}
    hidden = ("needs_split", "planned")        # a split or a plan lives on in its children; do not list it as dead
    items = [i for i in items if (i.get("release") or {}).get("reason") not in hidden]
    epoch = db.epochs.find_one({"verdict": None}, sort=[("openedAt", -1)])
    return {"status": status or {}, "needsYou": needs,
            "queue": {name: [row(i) for i in items if i["status"] in sts] for name, sts in groups.items()},
            "epoch": epoch and {"id": epoch["_id"], "hypothesis": epoch["hypothesis"], "target": epoch["target"]},
            "turns": list(db.swarm_turns.find().sort("startedAt", -1).limit(12)),
            "brakes": urgency.braked(db),
            "counters": list(db.swarm_counters.find())}


def detail(db, item_id):
    item = db.work_items.find_one({"_id": item_id})
    if not item:
        return None
    return {"item": item, "ask": ask(item), "turns": list(db.swarm_turns.find({"item": item_id}).sort("startedAt", 1)),
            "graveyard": queue.graveyard_for(db, item["element"], item_id)}
