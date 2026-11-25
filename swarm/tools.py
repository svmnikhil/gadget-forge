"""What an agent can ask of the swarm: its brief, a submission, a check. Three tools, served by the
Gadget Forge MCP server inside a swarm turn and nowhere else.

Every call is tied to the turn that the supervisor started: `ctx` carries that turn's agent, item and
worktree (set by the supervisor in the server's environment, not by the agent), and a call about any
other item, or by any other agent, is refused. Code validates each submission and moves the item; an
agent never sets a status and never marks its own work done.
"""
import re
from pathlib import Path

import yaml

from . import checks, elements, queue

ROOT = Path(__file__).resolve().parent.parent
NOTEBOOKS = ROOT / "data" / "swarm" / "notebooks"
NOTEBOOK_MAX_LINES = 200
ACCEPTANCE_DIR = "tests/acceptance/"
KINDS = {"conductor": ("design", "release", "plan"), "examiner": ("examined",),
         "builder": ("approach", "handoff", "release")}
SIMILAR = 0.6          # share of an approach's words found in a dead one before it counts as the same approach
MAX_REFUSALS = 3
MAX_PLAN = 5           # requests one planning turn may hand back
MAX_QUESTIONS = 3


class ToolError(ValueError):
    """Returned to the agent as {"refused": why}. Never raised past the tool boundary."""


def role(agent):
    return agent if agent in ("conductor", "examiner") else "builder"


def _mine(db, ctx, agent, item_id):
    if not ctx or not ctx.get("item"):
        raise ToolError("swarm tools work only inside a swarm turn")
    if agent is not None and agent != ctx["agent"]:
        raise ToolError(f"this turn belongs to the {ctx['agent']} agent")
    if item_id != ctx["item"]:
        raise ToolError(f"this turn is for item {ctx['item']} only")
    item = db.work_items.find_one({"_id": item_id})
    if not item:
        raise ToolError(f"no work item {item_id}")
    if (item.get("lease") or {}).get("holder") != ctx.get("turn"):
        raise ToolError("this turn no longer holds the item")
    return item


def _emap(ctx):
    repo = (ctx or {}).get("repo")
    return elements.load(Path(repo) / "swarm" / "elements.yaml") if repo else None


# -- notebook ---------------------------------------------------------------------------------------------

def notebook_path(agent):
    return NOTEBOOKS / f"{agent}.md"


def write_notebook(agent, text):
    """An agent's notebook is rewritten whole, never appended to, and capped so it stays worth reading."""
    lines = (text or "").strip().splitlines()
    if not lines:
        raise ToolError("the notebook is empty")
    if len(lines) > NOTEBOOK_MAX_LINES:
        raise ToolError(f"the notebook has {len(lines)} lines; the cap is {NOTEBOOK_MAX_LINES}. Rewrite it shorter.")
    NOTEBOOKS.mkdir(parents=True, exist_ok=True)
    notebook_path(agent).write_text("\n".join(lines) + "\n")


# -- pre-flight -------------------------------------------------------------------------------------------

def load_decisions(path=None):
    return yaml.safe_load(Path(path or ROOT / "swarm" / "decisions.yaml").read_text())["decisions"]


def _words(text):
    return {w for w in re.findall(r"[a-z0-9_]{4,}", (text or "").lower())}


def preflight(db, item, approach, decisions=None):
    """Why this approach may not be built, or None. Checked against the director's decisions and the graveyard."""
    for d in decisions if decisions is not None else load_decisions():
        if re.search(d["pattern"], approach, re.I):
            return f"forbidden by decision '{d['id']}': {d['rule']}"
    mine = _words(approach)
    for g in queue.graveyard_for(db, item["element"], item["_id"]):
        dead = _words(g["approach"])
        if mine and dead and len(mine & dead) / min(len(mine), len(dead)) >= SIMILAR:
            return f"already dead ({g['_id']}): {g['approach']} failed because {g['whyItFailed']}"
    return None


# -- swarm_brief ------------------------------------------------------------------------------------------

def brief(db, agent, item_id, ctx):
    try:
        item = _mine(db, ctx, agent, item_id)
    except ToolError as e:
        return {"refused": str(e)}
    acc = item["acceptance"]
    out = {"item": item["_id"], "title": item["title"], "request": item.get("request") or item["title"],
           "status": item["status"], "you_may_submit": [k for k in KINDS[role(agent)] if k != "plan"],
           "caps": {"turn_minutes": int(queue.HARD_CAP.total_seconds() // 60), "notebook_lines": NOTEBOOK_MAX_LINES}}
    refused = [d["what"] for d in item.get("decisions", []) if d["what"].startswith(("test refused", "design refused"))]
    if role(agent) == "conductor":
        raw = yaml.safe_load((Path(ctx.get("repo") or ROOT) / "swarm" / "elements.yaml").read_text())["elements"]
        out["elements"] = {n: (spec or {}).get("files", []) for n, spec in raw.items()}
        out["acceptance_tests_live_under"] = ACCEPTANCE_DIR
        out["earlier_designs_refused"] = refused[-3:]
        out["waits_for"] = item.get("dependsOn", [])
        others = list(db.work_items.find({"_id": {"$ne": item["_id"]}}).sort("createdAt", 1))
        out["landed"] = [f"{i['_id']}: {i['title']}" for i in others if i["status"] == "done"][-30:]
        if item.get("kind") == "plan":
            out["you_may_submit"] = ["plan"]
            out["this_is_a_planning_turn"] = (
                "Read swarm/plan/roadmap.md. Hand back, with swarm_submit kind `plan`, {note, requests, questions}: "
                f"at most {MAX_PLAN} requests, each {{request, after}} in plain words and sized for one element and one "
                f"turn, in the order they must land; and at most {MAX_QUESTIONS} questions, each {{question, then}}, for "
                "what only the director can decide. Do not repeat what has landed or is waiting on the director. "
                "If the roadmap has nothing left that can be done without the director, hand back no requests.")
            out["waiting_on_the_director"] = [f"{i['_id']}: {i['title']}" for i in others
                                              if i["status"] in ("blocked", "awaiting_director")]
            out["already_queued_behind_something"] = [f"{i['_id']}: {i['title']}" for i in others
                                                      if i["status"] in ("queued", "designed", "examined")]
            out["closed_without_landing"] = [f"{i['_id']}: {i['title']} ({(i.get('release') or {}).get('reason')}: "
                                             f"{((i.get('release') or {}).get('note') or '')[:160]})"
                                             for i in others if i["status"] in queue.DEAD
                                             and (i.get("release") or {}).get("reason") not in ("needs_split", "planned")][-15:]
            out["what_agents_said_comes_next"] = [f"{i['_id']}: {(i.get('handoff') or {}).get('next')}" for i in others
                                                  if (i.get("handoff") or {}).get("next")][-10:]
        return out
    out.update({"element": item["element"], "files_you_may_change": item["files"], "complexity": item["complexity"],
                "acceptance": {"test": acc["test"], "environment": acc["environment"], "expected": acc.get("expected"),
                               "source": acc["source"]}})
    if role(agent) == "examiner":
        out["earlier_tests_refused"] = refused[-3:]
        return out
    out["dead_approaches"] = [{"approach": g["approach"], "why": g["whyItFailed"]}
                              for g in queue.graveyard_for(db, item["element"], item["_id"])][-10:]
    out["earlier_attempts"] = [{"approach": a.get("approach"), "model": a.get("model"), "verdict": a["verdict"],
                                "said": a.get("summary")} for a in item.get("attempts", [])][-5:]
    out["failures_so_far"] = queue.failures(item)
    return out


# -- swarm_submit -----------------------------------------------------------------------------------------

def _design(db, item, p, ctx):
    files, acc, element = list(p.get("files") or []), dict(p.get("acceptance") or {}), p.get("element")
    test, source = acc.get("test") or "", acc.get("source") or ""
    if element not in elements.ELEMENTS:
        raise ToolError(f"element must be one of {list(elements.ELEMENTS)}")
    if not files:
        raise ToolError("name the files the item may change")
    emap = _emap(ctx)
    for f in files:
        owner = elements.owners(f, emap)
        if owner != [element]:
            raise ToolError(f"{f} belongs to {owner or 'no element'}, not {element}. One item, one element: "
                            "release with needs_split if the work crosses elements, and add a new file to "
                            "swarm/elements.yaml in a platform item first.")
    if not test.startswith(ACCEPTANCE_DIR) or not test.endswith(".py") or not Path(test).name.startswith("test_"):
        raise ToolError(f"the acceptance test must be a test_*.py file under {ACCEPTANCE_DIR}")
    if test in files:
        raise ToolError("the acceptance test cannot be one of the files the item may change")
    if "def test_" not in source or "assert" not in source:
        raise ToolError("the acceptance test must define at least one test with an assertion")
    if len(source) > 20000:
        raise ToolError("the acceptance test is too long; test one behaviour")
    try:
        queue.design(db, item["_id"], (p.get("title") or item["title"])[:120], element, files, acc,
                     p.get("complexity") or "hard")
    except queue.QueueError as e:
        raise ToolError(str(e))
    return {"accepted": True, "status": "designed", "next": "the Examiner reads the test before anything is built"}


def _examined(db, item, p, ctx):
    reason = (p.get("reason") or "").strip()
    if not reason:
        raise ToolError("say why, in a paragraph")
    if not p.get("accept"):
        queue.transition(db, item["_id"], "queued", who="agent", what=f"test refused by the examiner: {reason[:400]}",
                         lease=None)
        return {"accepted": True, "status": "queued", "next": "the Conductor designs it again"}
    # Code's own check before freezing: a test that passes while the feature does not exist proves nothing.
    seen = checks.acceptance_at(item, "HEAD", repo=ctx.get("repo") or ROOT, capabilities=ctx.get("capabilities", ("unit",)))
    if seen["ran"] and seen["passed"]:
        queue.transition(db, item["_id"], "queued", who="code", lease=None,
                         what="test refused by code: it already passes before anything is built")
        return {"accepted": False, "status": "queued", "why": "the test already passes before anything is built"}
    if not seen["ran"] and "not available here" not in seen["why"]:
        raise ToolError(f"the test could not be run to check it fails first: {seen['why'][:200]}")
    queue.mark_examined(db, item["_id"], ctx["agent"])
    db.work_items.update_one({"_id": item["_id"]}, {"$set": {"lease": None}, "$push": {"evidence": {
        "kind": "fails_before_build" if seen["ran"] else "not_run_before_build", "ref": seen.get("log"), "at": queue.now()}}})
    return {"accepted": True, "status": "examined", "next": "frozen; the element's agent builds it"}


def _approach(db, item, p):
    note = (p.get("approach") or "").strip()
    if len(note) < 20:
        raise ToolError("describe the approach in a few lines")
    if item["status"] != "preflight":
        raise ToolError(f"an approach is submitted before building (the item is {item['status']})")
    why = preflight(db, item, note)
    if why:
        refusals = item.get("refusals", 0) + 1
        db.work_items.update_one({"_id": item["_id"]}, {"$set": {"refusals": refusals}, "$push": {"decisions": {
            "who": "code", "what": f"approach refused: {why[:300]}", "at": queue.now()}}})
        if refusals >= MAX_REFUSALS:
            queue.transition(db, item["_id"], "examined", what="three approaches refused in pre-flight", lease=None,
                             refusals=0)
            return {"accepted": False, "why": why, "status": "examined", "next": "this turn is over"}
        return {"accepted": False, "why": why, "next": "choose a different approach and submit it"}
    queue.transition(db, item["_id"], "building", who="agent", what=f"approach: {note[:300]}", approach=note, refusals=0)
    return {"accepted": True, "status": "building", "next": "edit the item's files, swarm_run fast, then hand off"}


def _handoff(db, item, p, ctx):
    if item["status"] != "building":
        raise ToolError(f"a handoff follows an accepted approach (the item is {item['status']})")
    hand = {k: str(p.get(k) or "").strip()[:2000] for k in ("result", "deviations", "concerns", "findings", "next")}
    if not hand["result"]:
        raise ToolError("say what you built")
    from . import supervisor
    commit = supervisor.snapshot(ctx["worktree"], f"swarm {item['_id']}: handoff from {ctx['agent']}")
    queue.transition(db, item["_id"], "checking", who="agent", what="handed off; code runs the full checks",
                     handoff={**hand, "commit": commit, "at": queue.now()}, lease=None)
    return {"accepted": True, "status": "checking", "next": "code decides; you are done with this turn"}


def _children(db, item, children, questions, lo, hi):
    """Make a split's or a plan's children. Each child is a request in plain words. They are built in the order
    given: a child waits for the one before it unless it says otherwise with `after` (a list of positions,
    0 for the first child; an empty list means it waits for nothing)."""
    specs = []
    for c in children or []:
        text = str(c.get("request") if isinstance(c, dict) else c or "").strip()
        if text and text != "None":
            specs.append((text, c.get("after") if isinstance(c, dict) else None))
    asks = [q for q in (questions or []) if isinstance(q, dict) and str(q.get("question") or "").strip()
            and str(q.get("then") or "").strip()]
    if not lo <= len(specs) + len(asks) or len(specs) > hi or len(asks) > MAX_QUESTIONS:
        raise ToolError(f"hand back {lo} to {hi} children, each a request in plain words, and at most {MAX_QUESTIONS} "
                        "questions, each {question, then}")
    for n, (_, after) in enumerate(specs):
        if after is not None and not (isinstance(after, list) and all(isinstance(a, int) and 0 <= a < n for a in after)):
            raise ToolError(f"child {n}: `after` lists the positions of earlier children it waits for")
    kids = []
    for n, (text, after) in enumerate(specs):
        waits = [kids[a] for a in after] if after is not None else kids[-1:]
        kids.append(queue.request(db, text, source="split" if item.get("kind") != "plan" else "plan",
                                  source_ref=item["_id"], epoch=item.get("epoch"), depends_on=waits,
                                  parent=item["_id"])["_id"])
    asked = [queue.question(db, q["question"], q["then"], source_ref=item["_id"], parent=item["_id"])["_id"] for q in asks]
    return kids, asked


def _release(db, item, p):
    reason, note = p.get("reason"), (p.get("note") or "").strip()
    if reason == "missing_dependency" and p.get("waits_for"):
        # It names what it waits for: it stays in the queue behind those items and is not thrown away.
        known = [w for w in p["waits_for"] if db.work_items.find_one({"_id": w})]
        if not note or known != list(p["waits_for"]):
            raise ToolError("waits_for must be ids of items in the queue, with a note saying what was found")
        if item["status"] != "queued":
            raise ToolError("only an item that has not been designed can be put back to wait")
        db.work_items.update_one({"_id": item["_id"]}, {"$set": {"lease": None, "dependsOn": sorted(set(
            item.get("dependsOn", []) + known))}, "$push": {"decisions": {"who": "agent", "at": queue.now(),
            "what": f"waits for {', '.join(known)}: {note[:300]}"}}})
        return {"accepted": True, "status": "queued", "waits_for": known}
    if reason != "needs_split":
        try:
            queue.release(db, item["_id"], reason, note, graveyard=p.get("graveyard"))
        except queue.QueueError as e:
            raise ToolError(str(e))
        return {"accepted": True, "status": "released", "children": []}
    if not note:
        raise ToolError("a release needs a note saying what was found")
    if "released" not in queue.TRANSITIONS[item["status"]]:
        raise ToolError(f"an item that is {item['status']} cannot be released")
    kids, asked = _children(db, item, p.get("children"), p.get("questions"), 2, 4)
    queue.transition(db, item["_id"], "released", who="agent", what="released: needs_split", lease=None,
                     release={"reason": "needs_split", "note": note, "children": kids + asked})
    return {"accepted": True, "status": "released", "children": kids, "questions": asked}


def _plan(db, item, p):
    """The Conductor's answer to a planning turn: the next few requests, in order, and what only the director
    can decide. Nothing to hand back is a valid answer; the swarm then waits for the director."""
    note = (p.get("note") or "").strip()
    if item.get("kind") != "plan":
        raise ToolError("a plan is submitted only on a planning item")
    if not note:
        raise ToolError("say in a note what the plan rests on: what has landed and what the roadmap asks for next")
    kids, asked = _children(db, item, p.get("requests"), p.get("questions"), 0, MAX_PLAN)
    queue.transition(db, item["_id"], "released", who="agent", what=f"planned {len(kids)} requests, {len(asked)} questions",
                     lease=None, release={"reason": "planned", "note": note, "children": kids + asked})
    return {"accepted": True, "status": "released", "children": kids, "questions": asked}


def submit(db, item_id, kind, payload, ctx):
    """One submission. Returns {"accepted": bool, ...} or {"refused": why}; a refusal changes nothing."""
    try:
        item = _mine(db, ctx, None, item_id)
        agent = ctx["agent"]
        if kind not in KINDS[role(agent)]:
            raise ToolError(f"the {agent} agent may submit {list(KINDS[role(agent)])}, not {kind}")
        payload = payload or {}
        if payload.get("notebook"):
            write_notebook(agent, payload["notebook"])
        if kind == "plan":
            return _plan(db, item, payload)
        if item.get("kind") == "plan":
            raise ToolError("this is a planning item: submit kind `plan`")
        if kind == "design":
            return _design(db, item, payload, ctx)
        if kind == "examined":
            return _examined(db, item, payload, ctx)
        if kind == "approach":
            return _approach(db, item, payload)
        if kind == "handoff":
            return _handoff(db, item, payload, ctx)
        return _release(db, item, payload)
    except ToolError as e:
        return {"refused": str(e)}


# -- swarm_run --------------------------------------------------------------------------------------------

def run(db, item_id, check, ctx):
    """Run a named check. Agents have no shell; this is how they see whether their work passes."""
    try:
        item = _mine(db, ctx, None, item_id)
        repo, caps = ctx.get("repo") or ROOT, ctx.get("capabilities", ("unit",))
        if check == "acceptance_on_base":
            if not item["acceptance"]["source"]:
                raise ToolError("the item has no acceptance test yet")
            seen = checks.acceptance_at(item, "HEAD", repo=repo, capabilities=caps)
            if not seen["ran"]:
                return {"output": f"NOT RUN: {seen['why']}"}
            first = "PASSES before anything is built: this test proves nothing" if seen["passed"] else \
                    "FAILS before anything is built, as it should"
            return {"output": "\n".join([first] + [f"ERROR {n}: {r}" for n, r in seen["errors"][:5]])}
        if check not in ("fast", "full"):
            raise ToolError("check must be fast, full or acceptance_on_base")
        if role(ctx["agent"]) != "builder" or item["status"] != "building":
            raise ToolError("fast and full run on work in progress, after an accepted approach")
        from . import supervisor
        supervisor.snapshot(ctx["worktree"], f"swarm {item['_id']}: work in progress")
        res = checks.run(item, repo=repo, base=item["base"], branch=item["branch"], fast=check == "fast",
                         capabilities=caps)
        return {"output": checks.render(res), "verdict": res["verdict"]}
    except ToolError as e:
        return {"refused": str(e)}
