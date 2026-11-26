"""What an agent can ask of the swarm: its brief, a submission, a check. Three tools, served by the
Gadget Forge MCP server inside a swarm turn and nowhere else.

Every call is tied to the turn that the supervisor started: `ctx` carries that turn's agent, item and
worktree (set by the supervisor in the server's environment, not by the agent), and a call about any
other item, or by any other agent, is refused. Code validates each submission and moves the item; an
agent never sets a status and never marks its own work done.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import checks, director, elements, queue

ROOT = Path(__file__).resolve().parent.parent
NOTEBOOKS = ROOT / "data" / "swarm" / "notebooks"
NOTEBOOK_MAX_LINES = 200
ACCEPTANCE_DIR = "tests/acceptance/"
KINDS = {"conductor": ("design", "release", "plan", "plain", "examined", "card"), "examiner": ("examined", "card"),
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


# -- the live Space test, as the conductor sees it --------------------------------------------------------

SPACE_TEST = Path("data") / "m2a" / "results.json"
ROW_KEYS = ("space", "seed", "ok", "error", "call_ok", "call_error", "seconds", "proportion_error_pct", "outline_overlap")
SECRET_KEY = re.compile(r"token|secret|key|auth|passw|cookie|bearer|credential|session", re.I)
SECRET_VALUE = re.compile(r"^\s*(hf_|sk-|ghp_|gho_|github_pat_|xox[abp]-|bearer\s)", re.I)


def _safe_params(params):
    if not isinstance(params, dict):
        return None
    return {k: v for k, v in params.items() if not SECRET_KEY.search(str(k))
            and not (isinstance(v, str) and SECRET_VALUE.search(v))}


def _mean(values):
    values = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return sum(values) / len(values) if values else None


def space_test(repo):
    """The last live Space test, read from the main checkout's data/m2a/results.json: each row trimmed to what was
    measured and what was sent (never the prompt, a picture path or anything token-like), and each Space's means.
    No file, or one that cannot be read, is {'state': 'never_run'}. No network call."""
    path = Path(repo) / SPACE_TEST
    try:
        data = json.loads(path.read_text())
        raw = data["rows"]
        modified = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
        if not isinstance(raw, list) or not all(isinstance(r, dict) for r in raw):
            raise ValueError("rows is not a list of rows")
    except (OSError, ValueError, KeyError, TypeError):
        return {"state": "never_run"}
    rows = []
    for r in raw:
        row = {k: r.get(k) for k in ROW_KEYS}
        sent = r.get("sent")
        row["sent"] = ({"api_name": sent.get("api_name"), "params": _safe_params(sent.get("params"))}
                       if isinstance(sent, dict) else None)
        rows.append(row)
    spaces = []
    for name in dict.fromkeys(r["space"] for r in rows):
        mine = [r for r in rows if r["space"] == name]
        measured = [r for r in mine if r["ok"] is True]
        worked = [r for r in mine if r["call_ok"] is True]
        spaces.append({"space": name, "mean_proportion_error_pct": _mean(r["proportion_error_pct"] for r in measured),
                       "mean_outline_overlap": _mean(r["outline_overlap"] for r in measured),
                       "mean_seconds": _mean(r["seconds"] for r in worked),
                       "calls_ok": len(worked), "calls": len(mine)})
    return {"state": "finished", "modified": modified, "rows": rows, "spaces": spaces}


# -- swarm_brief ------------------------------------------------------------------------------------------

def brief(db, agent, item_id, ctx):
    try:
        item = _mine(db, ctx, agent, item_id)
    except ToolError as e:
        return {"refused": str(e)}
    acc = item["acceptance"]
    out = {"item": item["_id"], "title": item["title"], "request": item.get("request") or item["title"],
           "status": item["status"], "you_may_submit": [k for k in KINDS[role(agent)] if k not in ("plan", "plain", "card") and not (k == "examined" and role(agent) == "conductor")],
           "caps": {"turn_minutes": int(queue.HARD_CAP.total_seconds() // 60), "notebook_lines": NOTEBOOK_MAX_LINES}}
    refused = [d["what"] for d in item.get("decisions", []) if d["what"].startswith(("test refused", "design refused"))]
    if role(agent) in ("examiner", "conductor") and item["status"] in ("awaiting_director", "blocked"):
        return _card_brief(db, item, out, ctx)
    if role(agent) == "conductor" and item["status"] == "designed" and item.get("testBy") == "builder":
        out["you_may_submit"] = ["examined"]
        out["read_the_builders_test"] = (
            "This is hard work, and its builder wrote its own test. You did not write it, so read it. Does it fail "
            "for the right reason without the change, and would it catch the change being done badly? Submit kind "
            "`examined` with {accept: true or false, reason}. Accept unless the test would pass while `done_when` "
            "is not true. Do not ask for style changes.")
        out["done_when"] = acc.get("expected")
        out["test"] = {"path": acc["test"], "source": acc["source"]}
        out["what_the_builder_said"] = item.get("handoff") or {}
        out["files_changed"] = item.get("files", [])
        return out
    if item.get("kind") == "catchup":
        landed = db.work_items.find({"status": {"$in": ["applied", "observed", "done"]}, "plain": None}).sort("updatedAt", 1)
        out["you_may_submit"] = ["plain"]
        out["this_is_a_catch_up_turn"] = (
            "The director reads a brief of what landed. For each item below write one plain sentence of at most 160 "
            "characters saying what changed, for someone who will not read the code: no file names, paths, function "
            "names or item ids. Say who would notice it: `user` (someone using Gadget Forge sees or does something "
            "differently) or `swarm` (only the swarm's own machinery changed). Give `roadmap_step` when it is one of "
            "the numbered steps in swarm/plan/roadmap.md. Submit kind `plain` with items: {id: {plain, notice, roadmap_step}}.")
        out["landed_without_a_plain_line"] = [{"id": i["_id"], "title": i["title"], "request": (i.get("request") or "")[:500],
                                               "built": ((i.get("handoff") or {}).get("result") or "")[:400],
                                               "files": i.get("files", [])} for i in landed][:25]
        return out
    if role(agent) == "conductor":
        raw = yaml.safe_load((Path(ctx.get("repo") or ROOT) / "swarm" / "elements.yaml").read_text())["elements"]
        out["elements"] = {n: (spec or {}).get("files", []) for n, spec in raw.items()}
        out["questions"] = _questions(db)
        out["a_design_is_a_short_spec"] = SPEC_RULE
        out["asking_the_director"] = ASK_RULE
        out["acceptance_tests_live_under"] = ACCEPTANCE_DIR
        out["earlier_designs_refused"] = refused[-3:]
        out["waits_for"] = item.get("dependsOn", [])
        others = list(db.work_items.find({"_id": {"$ne": item["_id"]}}).sort("createdAt", 1))
        out["landed"] = [f"{i['_id']}: {i['title']}" for i in others if i["status"] == "done"][-30:]
        out["space_test"] = space_test(ctx.get("repo") or ROOT)
        if item.get("kind") == "plan":
            out["you_may_submit"] = ["plan"]
            out["this_is_a_planning_turn"] = (
                "Read swarm/plan/roadmap.md. Hand back, with swarm_submit kind `plan`, {note, requests, questions}: "
                f"at most {MAX_PLAN} requests in the order they must land, and at most {MAX_QUESTIONS} questions, each "
                "{question, then}, for what only the director can decide. Make each request a ready spec, so no "
                "second turn is spent designing it: {request, element, files, done_when, complexity, plain, notice, "
                "roadmap_step, after}. " + SPEC_RULE + " A request you cannot spec yet may be just {request, after}. "
                "Do not repeat what has landed or is waiting on the director. Product work comes first: at most one "
                "request in five may change the swarm's own files. If the roadmap has nothing left that can be done "
                "without the director, hand back no requests.")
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
    if item.get("testBy") == "builder" and role(agent) == "builder":
        out["done_when"] = acc.get("expected")
        out["you_write_the_test"] = (
            f"No test was written for you. Write your own at {acc['test']} (create the file; it is yours for this "
            "item): one or two tests that fail before your change and pass after it, and that would catch the change "
            "being done badly. Test what `done_when` says, not how you built it. Then build. swarm_run reads your test "
            "as it stands. At the handoff code freezes it and checks it fails without your change; a test that passes "
            "anyway is refused.")
        out["earlier_tests_refused"] = refused[-3:]
    if role(agent) == "examiner":
        out["earlier_tests_refused"] = refused[-3:]
        return out
    out["dead_approaches"] = [{"approach": g["approach"], "why": g["whyItFailed"]}
                              for g in queue.graveyard_for(db, item["element"], item["_id"])][-10:]
    out["earlier_attempts"] = [{"approach": a.get("approach"), "model": a.get("model"), "verdict": a["verdict"],
                                "said": a.get("summary")} for a in item.get("attempts", [])][-5:]
    out["failures_so_far"] = queue.failures(item)
    return out


def _card_brief(db, item, out, ctx):
    """What the Examiner needs to write the director's card: the ask, what the builder said, what code found, and
    the change itself."""
    import subprocess
    out["you_may_submit"] = ["card"]
    rules = ("Plain words for someone who will not read the code and has been away: no file names, paths, function or "
             "field names, HTTP verbs, status codes or item ids. You did not build this; say what you see, including "
             "what worries you.")
    if item.get("kind") == "question":
        out["write_the_directors_card"] = (
            "This is a question only the director can answer. " + rules + " Submit kind `card` with: headline (the "
            "question in one sentence, at most 140 characters), options (two to four, each {label, means}: a label of a "
            "few words and what happens if it is chosen), recommended (the position of the one you would choose) and "
            "because (why, in one sentence).")
        return out
    out["write_the_directors_card"] = (
        "The director must approve or reject this change. " + rules + " Submit kind `card` with: headline (what it is, "
        "one sentence, at most 140 characters); does (one to three lines: what changes for the person using Gadget "
        "Forge); unasked (up to three things the builder did that the request did not ask for, or an empty list); "
        "look_at (the one thing most worth the director's attention before saying yes); if_yes and if_no (what happens "
        "next, one sentence each); recommend (approve, reject or your_call) and because (one sentence).")
    out.update({"element": item["element"], "builder_says": item.get("handoff") or {}, "code_says": director.facts(item),
                "check": (item.get("lastCheck") or {}).get("summary"), "files_changed": item.get("files", [])})
    if item.get("base") and item.get("branch"):
        r = subprocess.run(["git", "diff", "--no-color", item["base"], item["branch"]], capture_output=True, text=True,
                           cwd=str(ctx.get("repo") or ROOT), errors="replace")
        out["the_change"] = r.stdout[:14000] + ("\n[cut]" if len(r.stdout) > 14000 else "")
    return out


ANSWER_MARK = re.compile(r"The director's answer \(\d{4}-\d{2}-\d{2}\): ")


def _questions(db):
    """Every item that is or was a question for the director, oldest first: its state and the answer given."""
    asked = db.work_items.find({"$or": [{"kind": "question"}, {"answeredAt": {"$exists": True, "$ne": None}}]}).sort("createdAt", 1)
    out = []
    for i in list(asked)[-30:]:
        answer = None
        if i.get("answeredAt"):
            state, parts = "answered", ANSWER_MARK.split(i.get("request") or "")
            answer = parts[-1] if len(parts) > 1 else None
        elif (i.get("release") or {}).get("reason") == "director_dropped":
            state = "dropped"
        else:
            state = "waiting"
        out.append({"id": i["_id"], "question": i["title"], "state": state, "answer": answer})
    return out


# -- swarm_submit -----------------------------------------------------------------------------------------

ASK_RULE = ("A question is only for a choice that is the director's to make. Never ask him to run, press, restart, "
            "open or check something: code does that. To run the live Space test, call swarm_run with check "
            "`space_test`; the server restarts itself on new code. When one option already works and the other needs "
            "repair, take the one that works and move on; do not spend turns or his time on a comparison he did not "
            "ask for. Write `then` in plain words too: no ids, file names or steps for yourself.")
SPEC_RULE = ("A spec names one `element`, the `files` it may change (all owned by that element), `done_when` (one or "
             "two sentences a test could prove), `complexity` (routine, standard, or hard: hard only for gate, safety, "
             "solver or schema logic), `plain` (one sentence for the director, at most 160 characters), `notice` (user "
             "or swarm) and `roadmap_step` when it has one. Do not write the test: the builder writes its own and code "
             "checks that it fails first. Prefer one larger item per roadmap step over several small ones.")


def test_path_for(item_id, title):
    slug = re.sub(r"[^a-z0-9]+", "_", str(title or "").lower()).strip("_")[:40].strip("_") or "item"
    return f"{ACCEPTANCE_DIR}test_{item_id.lower().replace('-', '_')}_{slug}.py"


def _spec(db, item, p, ctx):
    """A short spec: no test from the Conductor. Returns the reply for swarm_submit."""
    files, element = list(p.get("files") or []), p.get("element")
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
    done = str(p.get("done_when") or "").strip()
    if len(done) < 20:
        raise ToolError("say when it is done, in a sentence or two a test could prove (`done_when`)")
    said, problem = director.check_plain_line({"plain": p.get("plain"), "notice": p.get("notice"),
                                               "roadmap_step": p.get("roadmap_step")})
    if problem:
        raise ToolError(f"{problem}. A spec carries `plain` (one sentence, at most 160 characters), `notice` (user or "
                        "swarm) and, when it comes from the roadmap, `roadmap_step`.")
    title = (p.get("title") or item["title"])[:120]
    complexity = p.get("complexity") or "standard"
    try:
        queue.spec(db, item["_id"], title, element, files, complexity, done, test_path_for(item["_id"], title),
                   plain=said["plain"], notice=said["notice"], step=said["step"])
    except queue.QueueError as e:
        raise ToolError(str(e))
    return {"accepted": True, "status": "examined", "next": f"the {element} agent writes its own test and builds"}


def _design(db, item, p, ctx):
    if not (p.get("acceptance") or {}).get("source"):
        return _spec(db, item, p, ctx)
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
    said, problem = director.check_plain_line({"plain": p.get("plain"), "notice": p.get("notice"),
                                               "roadmap_step": p.get("roadmap_step")})
    if problem:
        raise ToolError(f"{problem}. A design carries `plain` (one sentence, at most 160 characters, saying what "
                        "changes for the person using Gadget Forge or for the swarm), `notice` (user or swarm) and, "
                        "when it comes from the roadmap, `roadmap_step`.")
    try:
        queue.design(db, item["_id"], (p.get("title") or item["title"])[:120], element, files, acc,
                     p.get("complexity") or "hard", plain=said["plain"], notice=said["notice"], step=said["step"])
    except queue.QueueError as e:
        raise ToolError(str(e))
    return {"accepted": True, "status": "designed", "next": "the Examiner reads the test before anything is built"}


def _examined(db, item, p, ctx):
    reason = (p.get("reason") or "").strip()
    if not reason:
        raise ToolError("say why, in a paragraph")
    if item.get("testBy") == "builder":            # the Conductor reading a hard item's test, after its checks passed
        if item["status"] != "designed":
            raise ToolError(f"there is no test waiting to be read (the item is {item['status']})")
        if p.get("accept"):
            queue.transition(db, item["_id"], "checking", who="agent", what=f"test read and accepted: {reason[:300]}",
                             testRead=True, lease=None)
            return {"accepted": True, "status": "checking", "next": "code checks it once more and decides"}
        queue.transition(db, item["_id"], "examined", who="agent", lease=None, testRead=False,
                         what=f"test refused by the conductor: {reason[:400]}")
        return {"accepted": True, "status": "examined", "next": "the builder writes a better test"}
    if role(ctx["agent"]) != "examiner":
        raise ToolError("the conductor agent may submit `examined` only for a test its builder wrote")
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
    extra = {}
    if item.get("testBy") == "builder":
        item = draft_test(db, item, ctx)
        seen = checks.acceptance_at(item, item["base"], repo=ctx.get("repo") or ROOT,
                                    capabilities=ctx.get("capabilities", ("unit",)))
        if seen["ran"] and seen["passed"]:
            raise ToolError("your test passes without your change, so it proves nothing. Make it test what "
                            "`done_when` says, then hand off again")
        db.work_items.update_one({"_id": item["_id"]}, {"$push": {"evidence": {
            "kind": "fails_before_build" if seen["ran"] else "not_run_before_build", "ref": seen.get("log"), "at": queue.now()}}})
        extra = {"testRead": False}
    commit = supervisor.snapshot(ctx["worktree"], f"swarm {item['_id']}: handoff from {ctx['agent']}")
    queue.transition(db, item["_id"], "checking", who="agent", what="handed off; code runs the full checks",
                     handoff={**hand, "commit": commit, "at": queue.now()}, lease=None, **extra)
    return {"accepted": True, "status": "checking", "next": "code decides; you are done with this turn"}


def draft_test(db, item, ctx):
    """Read the builder's own test from its worktree and freeze that copy on the item. Called before every check
    the builder asks for and again at the handoff, so what is judged is what was last read here."""
    acc = item["acceptance"]
    path = Path(ctx["worktree"]) / acc["test"]
    if not path.is_file():
        raise ToolError(f"write your test at {acc['test']} first")
    source = path.read_text(errors="replace")
    if "def test_" not in source or "assert" not in source:
        raise ToolError("your test must define at least one test with an assertion")
    if len(source) > 20000:
        raise ToolError("your test is too long; test what `done_when` says")
    acc = {**acc, "source": source, "hash": queue.test_hash(source), "examinedBy": "code", "examinedAt": queue.now()}
    db.work_items.update_one({"_id": item["_id"]}, {"$set": {"acceptance": acc}})
    return db.work_items.find_one({"_id": item["_id"]})


def _children(db, item, children, questions, lo, hi, ctx=None):
    """Make a split's or a plan's children. Each child is a request in plain words. They are built in the order
    given: a child waits for the one before it unless it says otherwise with `after` (a list of positions,
    0 for the first child; an empty list means it waits for nothing)."""
    specs = []
    for c in children or []:
        text = str(c.get("request") if isinstance(c, dict) else c or "").strip()
        if text and text != "None":
            specs.append((text, c.get("after") if isinstance(c, dict) else None, c if isinstance(c, dict) else {}))
    asks = [q for q in (questions or []) if isinstance(q, dict) and str(q.get("question") or "").strip()
            and str(q.get("then") or "").strip()]
    cards = []
    for n, q in enumerate(asks):
        card, problem = director.check_card({"headline": q.get("question"), "options": q.get("options"),
                                             "recommended": q.get("recommended"), "because": q.get("because")}, question=True)
        if problem:
            raise ToolError(f"question {n}: {problem}. A question is {{question, then, options, recommended, because}}: "
                            "the question in one plain sentence of at most 140 characters; two to four options, each "
                            "{label, means} saying what happens if it is chosen; the position of the one you would "
                            "choose and why. The director answers with one click.")
        cards.append(card)
    if not lo <= len(specs) + len(asks) or len(specs) > hi or len(asks) > MAX_QUESTIONS:
        raise ToolError(f"hand back {lo} to {hi} children, each a request in plain words, and at most {MAX_QUESTIONS} "
                        "questions, each {question, then}")
    for n, (_, after, _c) in enumerate(specs):
        if after is not None and not (isinstance(after, list) and all(isinstance(a, int) and 0 <= a < n for a in after)):
            raise ToolError(f"child {n}: `after` lists the positions of earlier children it waits for")
    kids = []
    for n, (text, after, child) in enumerate(specs):
        waits = [kids[a] for a in after] if after is not None else kids[-1:]
        kid = queue.request(db, text, source="split" if item.get("kind") != "plan" else "plan",
                            source_ref=item["_id"], epoch=item.get("epoch"), depends_on=waits, parent=item["_id"])
        kids.append(kid["_id"])
        if child.get("element") and ctx is not None:
            # A ready spec: no second Conductor turn to design it. One that does not hold up stays a plain request.
            try:
                _spec(db, kid, {**child, "title": child.get("title") or text[:120]}, ctx)
            except ToolError as e:
                db.work_items.update_one({"_id": kid["_id"]}, {"$push": {"decisions": {
                    "who": "code", "what": f"design refused: {str(e)[:300]}", "at": queue.now()}}})
    asked = [queue.question(db, q["question"], q["then"], source_ref=item["_id"], parent=item["_id"], card=card)["_id"]
             for q, card in zip(asks, cards)]
    return kids, asked


def _release(db, item, p, ctx=None):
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
    kids, asked = _children(db, item, p.get("children"), p.get("questions"), 2, 4, ctx)
    queue.transition(db, item["_id"], "released", who="agent", what="released: needs_split", lease=None,
                     release={"reason": "needs_split", "note": note, "children": kids + asked})
    return {"accepted": True, "status": "released", "children": kids, "questions": asked}


def _plan(db, item, p, ctx=None):
    """The Conductor's answer to a planning turn: the next few requests, in order, and what only the director
    can decide. Nothing to hand back is a valid answer; the swarm then waits for the director."""
    note = (p.get("note") or "").strip()
    if item.get("kind") != "plan":
        raise ToolError("a plan is submitted only on a planning item")
    if not note:
        raise ToolError("say in a note what the plan rests on: what has landed and what the roadmap asks for next")
    kids, asked = _children(db, item, p.get("requests"), p.get("questions"), 0, MAX_PLAN, ctx)
    queue.transition(db, item["_id"], "released", who="agent", what=f"planned {len(kids)} requests, {len(asked)} questions",
                     lease=None, release={"reason": "planned", "note": note, "children": kids + asked})
    return {"accepted": True, "status": "released", "children": kids, "questions": asked}


def _card(db, item, p):
    """The Examiner's plain-words card for something waiting on the director. It changes nothing about the item
    but what the director reads; the facts beside it are code's."""
    is_question = item.get("kind") == "question" and item["status"] == "blocked"
    if item["status"] != "awaiting_director" and not is_question:
        raise ToolError("a card is written only for something waiting on the director")
    card, problem = director.check_card(p, question=is_question)
    if problem:
        raise ToolError(problem)
    db.work_items.update_one({"_id": item["_id"]}, {"$set": {"card": {**card, "by": "examiner", "at": queue.now()},
                                                            "lease": None}})
    return {"accepted": True, "next": "the director reads it; you are done with this turn"}


def _plain(db, item, p):
    """The Conductor's catch-up: one plain sentence for each landed item that has none."""
    if item.get("kind") != "catchup":
        raise ToolError("plain lines are submitted only on a catch-up item")
    lines, saved = p.get("items") or {}, 0
    if not isinstance(lines, dict) or not lines:
        raise ToolError("items is {item id: {plain, notice, roadmap_step}}")
    for item_id, entry in lines.items():
        said, problem = director.check_plain_line(entry)
        if problem:
            raise ToolError(f"{item_id}: {problem}")
    for item_id, entry in lines.items():
        said, _ = director.check_plain_line(entry)
        upd = {"plain": said["plain"], "notice": said["notice"]}
        if said["step"] is not None:
            upd["step"] = said["step"]
        saved += db.work_items.update_one({"_id": item_id, "plain": None}, {"$set": upd}).modified_count
    queue.transition(db, item["_id"], "released", who="agent", what=f"said {saved} landed items in plain words",
                     lease=None, release={"reason": "caught_up", "note": f"{saved} items", "children": []})
    return {"accepted": True, "saved": saved}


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
        if kind == "card":
            return _card(db, item, payload)
        if kind == "plain":
            return _plain(db, item, payload)
        if item.get("kind") == "catchup":
            raise ToolError("this is a catch-up item: submit kind `plain`")
        if kind == "plan":
            return _plan(db, item, payload, ctx)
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
        return _release(db, item, payload, ctx)
    except ToolError as e:
        return {"refused": str(e)}


# -- swarm_run --------------------------------------------------------------------------------------------

def _run_space_test(ctx, wait=150, opener=None):
    """Ask Gadget Forge's own server to run the live Space test, and wait for it. The server holds the token and
    makes the calls; nothing here reads it, and what comes back is the state and counts only. This exists so the
    swarm never has to ask the director to press the button."""
    import os
    import time
    import urllib.error
    import urllib.request
    if role(ctx["agent"]) != "conductor":
        raise ToolError("only the conductor runs the Space test")
    base = f"http://127.0.0.1:{int(os.environ.get('GF_PORT', os.environ.get('PORT', '7610')))}"
    opener = opener or (lambda req, timeout: urllib.request.urlopen(req, timeout=timeout))

    def call(path, method="GET"):
        try:
            with opener(urllib.request.Request(base + path, method=method, data=b"" if method == "POST" else None), 10) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {}
        except (OSError, ValueError) as e:
            return 0, {"detail": type(e).__name__}

    code, said = call("/space-test/run", "POST")
    if code == 0:
        return {"output": "NOT RUN: Gadget Forge's server did not answer. Nothing for the director to do; try on a later turn."}
    if code == 409 and "token" in str(said.get("detail", "")).lower():
        return {"output": "NOT RUN: no Hugging Face token is saved. This is the one thing to ask the director: to "
                          "save a token in the field on the Bench page."}
    end = time.time() + wait
    state = {}
    while time.time() < end:
        _, state = call("/space-test")
        if state.get("state") not in ("running", None):
            break
        time.sleep(3)
    if state.get("state") == "running":
        return {"output": "STILL RUNNING: the Space test is under way. Its results will be in `space_test` in your next brief."}
    spaces = state.get("spaces") or []
    lines = [f"{s.get('space')}: {s.get('calls_ok', s.get('worked', 0))} of {s.get('calls', 0)} calls worked" for s in spaces][:8]
    return {"output": "\n".join([f"Space test {state.get('state')}" + (f" ({state.get('error')})" if state.get("error") else "")]
                                + lines + ["The details are in `space_test` in your next brief."])}


def run(db, item_id, check, ctx):
    """Run a named check. Agents have no shell; this is how they see whether their work passes."""
    try:
        item = _mine(db, ctx, None, item_id)
        repo, caps = ctx.get("repo") or ROOT, ctx.get("capabilities", ("unit",))
        if check == "space_test":
            return _run_space_test(ctx)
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
        if item.get("testBy") == "builder":
            item = draft_test(db, item, ctx)
        if role(ctx["agent"]) != "builder" or item["status"] != "building":
            raise ToolError("fast and full run on work in progress, after an accepted approach")
        from . import supervisor
        supervisor.snapshot(ctx["worktree"], f"swarm {item['_id']}: work in progress")
        res = checks.run(item, repo=repo, base=item["base"], branch=item["branch"], fast=check == "fast",
                         capabilities=caps)
        return {"output": checks.render(res), "verdict": res["verdict"]}
    except ToolError as e:
        return {"refused": str(e)}
