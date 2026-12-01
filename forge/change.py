"""Changing a gadget the crew has already designed: one road for every such request, from any surface.

A person asks for something the stage at work cannot do: another option for a choice they made, a change to
what the gadget must do, or a stage that passed done again. Whoever hears it hands it to Steve, who turns it
into a change order. Code then does what a model should not be trusted with:

- it checks the order points at the person's own message, and carries their words verbatim; a retelling is
  where multi-agent systems lose facts and, worse, the rules attached to them;
- it works out the cost of the change from the method itself (which stages run again, which are kept, who does
  each), so the person sees the same impact whoever proposed it;
- nothing changes until the person accepts. Then code makes the change, and every stage that runs again is
  briefed with the order itself: the person's words, what changes, and what must still hold.

Each accepted or declined order is kept as one itemised entry (never a rewritten summary), so Steve's next
triage sees how this person's requests were read before. Those entries inform; they never outrank a gate.

A choice changes through the same road when the person picks it themselves in the viewer: an order with no
crew in it.
"""
from typing import Literal, Optional

from bson import ObjectId
from pydantic import BaseModel, Field

from . import choices, gitops, hashes, ledger, skills, thread
from .learnings import write_learning

KINDS = ("choice", "spec", "stage")
DESIGN_GATES = ("goal_spec", "physics_calcs", "electrical_bench", "firmware_bench", "body_bench", "acceptance")
NAMES = {"goal_spec": "Goal spec", "physics_calcs": "Power calculations", "electrical_bench": "Wiring",
         "firmware_bench": "Firmware", "body_bench": "Body", "acceptance": "Final review"}
WHO = {"goal_spec": "Steve", "physics_calcs": "Tesla", "electrical_bench": "Tesla", "firmware_bench": "Linus",
       "body_bench": "Archie", "acceptance": "a reviewer who did not design it"}
# What a choice fixes, and the first stage that reads it. A later stage builds on every earlier one, so a change
# reruns its first stage and everything after it.
FIRST_READER = {"power": "goal_spec", "place": "goal_spec", "seen_from": "body_bench", "breadboardId": "electrical_bench",
                "wall": "body_bench"}
# A crew member's own decision, which fixes nothing code reads, is read first at that member's first stage.
OWNERS_FIRST = {"Steve": "goal_spec", "Tesla": "physics_calcs", "Linus": "firmware_bench", "Archie": "body_bench"}
OPEN = {"$nin": ["done", "failed", "cancelled"]}


class ChangeOrder(BaseModel):
    """Steve's reading of one request. Code fills in the person's words and the cost; you say what kind it is."""
    kind: Literal["choice", "spec", "stage"] = Field(
        description="choice: another option for a decision the person made (or a new option for it); spec: what the gadget "
                    "must do changes; stage: a stage that passed must be done again or done differently, with the "
                    "choices and the goal spec as they are")
    decision: Optional[str] = Field(None, description="choice: the decision's id, from current_choices")
    option: Optional[str] = Field(None, description="choice: the option's id; an offered one, or new_option's id")
    new_option: Optional[choices.Option] = Field(None, description="choice: only when no offered option is what they asked for")
    stage: Optional[str] = Field(None, description="stage: the gate id to do again, from stages")
    what_changes: str = Field(description="what changes, in at most 30 words, in the terms of the stage that does it")
    keep: list[str] = Field(default_factory=list, max_length=6,
                            description="what must still hold after the change: each quoted exactly from the person's "
                                        "words, their choices or the goal spec")
    plain: str = Field(description="what you tell the person, in at most 40 plain words, no jargon")


def _words(db, user, slug, message_id=None):
    """The person's message this order answers: the one named, else their latest. Never a system note."""
    q = {"userId": user, "slug": slug, "role": "user", "source": {"$ne": "system"}}
    if message_id:
        try:
            q["_id"] = ObjectId(str(message_id))
        except Exception:
            return None
    return db.messages.find_one(q, sort=[("ts", -1)])


def _idea_job(db, user, slug):
    """The job whose design is the idea now: an open change or first design if there is one, else the last landed."""
    j = db.jobs.find_one({"createdBy": user, "ideaSlug": slug, "status": OPEN}, sort=[("createdAt", -1)])
    return j or db.jobs.find_one({"createdBy": user, "ideaSlug": slug, "status": "done"}, sort=[("createdAt", -1)]) \
        or db.jobs.find_one({"createdBy": user, "ideaSlug": slug}, sort=[("createdAt", -1)])


def current_choices(db, user, slug):
    from . import session
    job = _idea_job(db, user, slug)
    return session.offered_choices(db, job["_id"]) if job else {"decisions": [], "picks": None}


def first_stage(order, offered=None):
    """The first stage that reads what the order changes."""
    if order["kind"] == "spec":
        return "goal_spec"
    if order["kind"] == "stage":
        return order["stage"]
    d = next((d for d in (offered or {}).get("decisions", []) if d["id"] == order["decision"]), {})
    was = ((offered or {}).get("picks") or {}).get(order["decision"])
    now = order.get("option") or (order.get("new_option") or {}).get("id")
    keys = set()                                 # what either the old or the new option fixes
    for o in d.get("options", []) + ([order["new_option"]] if order.get("new_option") else []):
        if o["id"] in (was, now):
            keys |= {k for k, v in (o.get("sets") or {}).items() if v}
    firsts = [FIRST_READER[k] for k in keys if k in FIRST_READER] or [OWNERS_FIRST.get(d.get("owner"), "goal_spec")]
    return min(firsts, key=DESIGN_GATES.index)


def impact(first):
    """Which stages run again and who does them, and which are kept as they are."""
    i = DESIGN_GATES.index(first)
    return {"rerun": [{"gate": g, "name": NAMES[g], "who": WHO[g]} for g in DESIGN_GATES[i:]],
            "kept": [{"gate": g, "name": NAMES[g]} for g in DESIGN_GATES[:i]]}


def problems(order, offered, stages):
    out = []
    if order["kind"] == "choice":
        d = next((d for d in offered.get("decisions", []) if d["id"] == order.get("decision")), None)
        if not d:
            return [f"decision must be one of: {', '.join(x['id'] for x in offered.get('decisions', [])) or 'none (no choices were made)'}"]
        ids = [o["id"] for o in d["options"]]
        if order.get("new_option"):
            n = order["new_option"]
            if n["id"] in ids:
                out.append(f"new_option's id '{n['id']}' is already an option; pick it with `option` instead")
            trial = {"decisions": [{**x, "options": x["options"] + ([{**n, "recommended": False}] if x["id"] == d["id"] else [])}
                                   for x in offered["decisions"]]}
            out += [p for p in choices.problems(trial, _breadboards()) if "recommended" not in p and "over 4" not in p]
            if order.get("option") not in (None, n["id"]):
                out.append("with new_option, option is new_option's id")
        elif order.get("option") not in ids:
            out.append(f"option must be one of {', '.join(ids)}, or give new_option")
        if (offered.get("picks") or {}).get(d["id"]) == (order.get("option") or (order.get("new_option") or {}).get("id")):
            out.append("that is already their choice")
    elif order["kind"] == "stage" and order.get("stage") not in stages:
        out.append(f"stage must be one of: {', '.join(stages)}")
    if len(order["plain"].split()) > 40:
        out.append("plain is over 40 words")
    if len(order["what_changes"].split()) > 30:
        out.append("what_changes is over 30 words")
    return out


def _breadboards():
    from .tray import bench_parts
    return {k for k, p in bench_parts().items() if p.get("category") == "breadboard"}


def triage_brief(db, user, slug, message_id=None):
    """Steve's brief for reading one request: everything he needs, nothing retold."""
    m = _words(db, user, slug, message_id)
    if not m:
        return {"ok": False, "reason": "there is no message from the person on this idea to triage"}
    job = _idea_job(db, user, slug)
    if job and job["status"] == "awaiting_choices":
        return {"ok": False, "reason": "the person is still making their first choices: they pick on the screen; end your turn"}
    offered = current_choices(db, user, slug)
    from . import session
    past = [{"they_said": d.get("said"), "read_as": d["text"], "outcome": d.get("outcome")}
            for d in db.learnings.find({"userId": user, "kind": "change"}).sort("ts", -1).limit(6)]
    gates = {g["gateId"]: g["status"] for g in (job or {}).get("gates", [])}
    spec = None
    if job:
        from . import views
        spec = views.branch_json(job, "phase-1/goalspec.json")
    return {"ok": True, "role": "Steve", "message_id": str(m["_id"]), "they_said": m["text"], "idea": job and session._idea_text(job),
            "current_choices": [{"id": d["id"], "owner": d["owner"], "question": d["question"],
                                 "picked": (offered.get("picks") or {}).get(d["id"]),
                                 "options": [{k: o.get(k) for k in ("id", "name", "line", "sets", "extra_cost_cad", "size")} for o in d["options"]]}
                                for d in offered.get("decisions", [])],
            "goal_spec": spec, "stages": {g: {"name": NAMES[g], "who": WHO[g], "status": gates.get(g, "not run")} for g in DESIGN_GATES},
            "how_requests_were_read_before": past,
            "skills_given": [n for n, _ in skills.for_member("Steve", {"always"}, at="triage")],
            "role_instructions": "\n\n".join(t for _, t in skills.for_member("Steve", {"always"}, at="triage")),
            "task": ("Read what the person asked as their product owner would, and decide what kind of change it is. If one of their "
                     "choices answers it (a smaller breadboard is the breadboard choice; see-through walls are the wall choice), "
                     "it is a choice: pick the offered option that is what they asked for, or give new_option when none is. "
                     "If it changes what the gadget must do or be like (its size, a feature, a limit), it is spec. If the "
                     "choices and the spec already allow it and a stage just did it badly, it is stage. Then call "
                     "forge_propose_change. Code works out what it costs the crew and shows the person; they accept or not. "
                     "If it is only a question, answer it with forge_say instead. If it cannot be done at all on this bench, "
                     "say why with forge_ask and offer what can."),
            "submit_schema": ChangeOrder.model_json_schema()}


def propose(db, user, slug, order, message_id=None, source="headless", by="Steve"):
    """Check a change order, work out its cost and put it to the person. Nothing changes yet."""
    from . import session
    try:
        order = ChangeOrder.model_validate(order).model_dump()
    except Exception as e:
        return {"proposed": False, "reason": f"the order does not match the schema: {e}"[:600]}
    m = _words(db, user, slug, message_id)
    if not m and by != "person":
        return {"proposed": False, "reason": "there is no message from the person to answer"}
    offered = current_choices(db, user, slug)
    job = _idea_job(db, user, slug)
    if job and job["status"] == "awaiting_choices":
        return {"proposed": False, "reason": "the person is still making their first choices; nothing is changed before they do"}
    bad = problems(order, offered, [g for g in DESIGN_GATES if g != "acceptance"])
    if bad:
        return {"proposed": False, "reason": "; ".join(bad)[:800]}
    first = first_stage(order, offered)
    cost = impact(first)
    if order["kind"] == "choice":
        d = next(d for d in offered["decisions"] if d["id"] == order["decision"])
        opts = d["options"] + ([order["new_option"]] if order.get("new_option") else [])
        order["option"] = order.get("option") or order["new_option"]["id"]
        order["from"] = next((o["name"] for o in opts if o["id"] == (offered.get("picks") or {}).get(d["id"])), None)
        order["to"] = next(o["name"] for o in opts if o["id"] == order["option"])
        order["question"] = d["question"]
    db.changes.update_many({"userId": user, "slug": slug, "status": "proposed"}, {"$set": {"status": "superseded"}})
    doc = {"userId": user, "slug": slug, "order": order, "said": m["text"] if m else None,
           "messageId": m["_id"] if m else None, "first": first, "impact": cost, "status": "proposed", "by": by,
           "baseJob": job and job["_id"], "ts": ledger.now()}
    cid = db.changes.insert_one(doc).inserted_id
    if by != "person":
        mid = thread.say(db, user, slug, order["plain"], source, kind="proposal")
        db.messages.update_one({"_id": mid}, {"$set": {"changeId": cid}})
    return {"proposed": True, "changeId": str(cid), "reruns": [r["name"] for r in cost["rerun"]],
            "kept": [k["name"] for k in cost["kept"]],
            "next": "The person sees this change and its cost, and accepts or declines it in the viewer. End your turn."}


def card(db, change_id):
    d = db.changes.find_one({"_id": ObjectId(str(change_id))})
    if not d:
        return None
    o = d["order"]
    return {"id": str(d["_id"]), "status": d["status"], "kind": o["kind"], "plain": o["plain"], "said": d.get("said"),
            "from": o.get("from"), "to": o.get("to"), "question": o.get("question"), "what_changes": o["what_changes"],
            "keep": o.get("keep", []), "rerun": d["impact"]["rerun"], "kept": d["impact"]["kept"], "by": d.get("by")}


def _apply_files(ddir, d):
    o = d["order"]
    if o["kind"] != "choice":
        return
    if o.get("new_option"):
        choices.add_option(ddir, o["decision"], o["new_option"])
    choices.repick(ddir, o["decision"], o["option"], said=d.get("said"))


def _keep(db, job, gate_ids, note):
    """Stages the change does not touch: code runs each one's check again on the design as it stands. A stage
    that still passes is kept; one that does not is left for the crew."""
    from . import session
    ddir = gitops.design_dir(job["createdBy"], job["ideaSlug"])
    kept = []
    for g in job["gates"]:
        if g["gateId"] not in gate_ids:
            continue
        try:
            passed, output, paths = session.RUN[g["check"]](ddir)
        except Exception as e:
            passed, output, paths = False, f"{type(e).__name__}: {e}", []
        if not passed:
            break
        ledger.record_gate(db, job["_id"], g["gateId"], g["check"], 1, True, hashes.input_hash(paths),
                           hashes.system_hashes(g["dependsOn"], ddir), f"kept: {note}. {output}"[:900])
        kept.append(g["gateId"])
    return kept


def accept(db, change_id, by="the person"):
    """Make the change. On a gadget with a version this is a change on a branch, landing as the next version; on a
    first design that is still being made, or a change still open, it is made in that job, which carries on."""
    from . import session
    d = db.changes.find_one({"_id": ObjectId(str(change_id))})
    if not d or d["status"] != "proposed":
        return {"accepted": False, "reason": f"this change is {d['status'] if d else 'unknown'}"}
    user, slug, o = d["userId"], d["slug"], d["order"]
    first = d["first"]
    rerun = [r["gate"] for r in d["impact"]["rerun"]]
    job = db.jobs.find_one({"createdBy": user, "ideaSlug": slug, "status": OPEN}, sort=[("createdAt", -1)])
    landed = (db.ideas.find_one({"userId": user, "slug": slug}) or {}).get("mainSha")
    if job is None and not landed:
        job = session.first_design(db, user, slug)
    if job is not None:                                          # made in the job that is open (or the first design)
        session._on_branch(job)
        ddir = gitops.design_dir(user, slug)
        _apply_files(ddir, d)
        gitops.commit(f"{slug}: a change the person accepted: {o['what_changes'][:80]}", only=[ddir / "phase-0"])
        again = [g["gateId"] for g in job["gates"] if g["gateId"] in rerun]
        ledger.reopen(db, job["_id"], again, f"changed: {o['what_changes']}")
        for g in again:                                          # every stage that runs again gets a full set of tries
            db.actions.insert_one({"jobId": job["_id"], "gateId": g, "kind": "plan", "label": f"carried on by {by}: change accepted",
                                   "status": "verified", "attempt": 0, "planned": False, "ts": ledger.now(), "result": o["plain"][:600]})
        ledger.set_job(db, job["_id"], status="running", runnerId=session.OWNER)
        db.jobs.update_many({"createdBy": user, "ideaSlug": slug, "_id": {"$ne": job["_id"]}, "status": OPEN},
                            {"$set": {"status": "cancelled"}})
        job_id = job["_id"]
    else:                                                        # a change to a landed version
        r = session.start(db, d.get("said") or o["what_changes"], user, slug)
        job_id = ObjectId(r["jobId"])
        job = session._job(db, job_id)
        session._on_branch(job)
        ddir = gitops.design_dir(user, slug)
        _apply_files(ddir, d)
        gitops.commit(f"{slug}: a change the person accepted: {o['what_changes'][:80]}", only=[ddir / "phase-0"])
        _keep(db, session._job(db, job_id), [g for g in DESIGN_GATES if g not in rerun], "the change does not touch it")
    db.jobs.update_one({"_id": job_id}, {"$addToSet": {"changeIds": d["_id"]}})
    db.changes.update_one({"_id": d["_id"]}, {"$set": {"status": "accepted", "jobId": job_id, "acceptedBy": by, "acceptedAt": ledger.now()}})
    _learn(db, d, "accepted")
    names = ", ".join(r["name"] for r in d["impact"]["rerun"])
    thread.say(db, user, slug, f"Change accepted: {o['plain']} Running again: {names}.", "system", role="event", job_id=job_id)
    thread.wake(db, user, slug, f"[From Gadget Forge, not the user] The person accepted a change ({o['what_changes']}). "
                                f"Call forge_brief('{job_id}'): its change_order says exactly what to do.")
    return {"accepted": True, "jobId": str(job_id), "reruns": rerun}


def decline(db, change_id, by="the person"):
    d = db.changes.find_one({"_id": ObjectId(str(change_id))})
    if not d or d["status"] != "proposed":
        return {"declined": False, "reason": f"this change is {d['status'] if d else 'unknown'}"}
    db.changes.update_one({"_id": d["_id"]}, {"$set": {"status": "declined", "declinedBy": by}})
    _learn(db, d, "declined")
    thread.say(db, d["userId"], d["slug"], "Change turned down; nothing was changed.", "system", role="event")
    return {"declined": True}


def _learn(db, d, outcome):
    """One itemised entry per order: what they said, how it was read, what they did with it."""
    o = d["order"]
    read = f"{o['kind']}: " + (f"{o.get('question')} -> {o.get('to')}" if o["kind"] == "choice" else
                               f"{o.get('stage') or 'goal spec'}: {o['what_changes']}")
    db.learnings.insert_one({"userId": d["userId"], "ideaSlug": d["slug"], "gate": d["first"], "kind": "change",
                             "said": (d.get("said") or "")[:300], "text": read[:400], "outcome": outcome, "ts": ledger.now()})


def for_brief(db, job, gate_id):
    """The accepted orders this stage runs again for, exactly as accepted."""
    out = []
    for d in db.changes.find({"_id": {"$in": job.get("changeIds", [])}, "status": "accepted"}).sort("ts", 1):
        if gate_id not in [r["gate"] for r in d["impact"]["rerun"]]:
            continue
        o = d["order"]
        out.append({"the_person_said": d.get("said"), "kind": o["kind"], "what_changes": o["what_changes"],
                    **({"choice": {"question": o.get("question"), "was": o.get("from"), "now": o.get("to")}} if o["kind"] == "choice" else {}),
                    "must_still_hold": o.get("keep", [])})
    if not out:
        return None
    return {"orders": out, "rule": "This stage runs again because the person accepted these changes. Make them, keep everything "
                                   "in must_still_hold and everything they did not ask to change, and say in your forge_say what "
                                   "changed because of them."}


def change_choice(db, user, slug, decision, option, said=None):
    """The person picks another option for one of their choices, themselves, in the viewer: an order with no crew in
    it, proposed and accepted in one step."""
    offered = current_choices(db, user, slug)
    d = next((x for x in offered.get("decisions", []) if x["id"] == decision), None)
    if not d:
        return {"changed": False, "reason": "no such choice on this idea"}
    o = next((x for x in d["options"] if x["id"] == option), None)
    if not o:
        return {"changed": False, "reason": "no such option"}
    order = {"kind": "choice", "decision": decision, "option": option,
             "what_changes": f"{d['question']} now: {o['name']}", "keep": [],
             "plain": f"You changed '{d['question']}' to {o['name']}."}
    r = propose(db, user, slug, order, source="viewer", by="person")
    if not r.get("proposed"):
        return {"changed": False, "reason": r.get("reason")}
    if said:
        db.changes.update_one({"_id": ObjectId(r["changeId"])}, {"$set": {"said": said}})
    a = accept(db, r["changeId"], by="the person")
    return {"changed": a.get("accepted", False), **a, "changeId": r["changeId"]}
