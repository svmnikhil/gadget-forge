"""What the director is shown, in words a person can decide from.

Three things live here:
  - plain(): the test a sentence must pass to be shown to the director (no code, no file paths, short);
  - facts(): what code itself knows about an ask (why it is asked, what was checked, what was not), said plainly;
  - brief(): what happened since the director last caught up. Every number in it is counted by code.

The plain-words part of a decision card is written by an agent that did not build the change (the Examiner),
checked here, and always shown beside the facts code produced. An agent never writes a number on this page.
"""
import re
from pathlib import Path

from . import queue

ROOT = Path(__file__).resolve().parent.parent
LANDED = ("applied", "observed", "done")
NOTICE = ("user", "swarm")            # who would notice the change: someone using Gadget Forge, or only the swarm
CODEY = re.compile(r"`|[\w.-]+/[\w./-]+|\b\w+\.(py|js|html|css|md|json|yaml|yml|txt|sh)\b|\b[a-z]+_[a-z_]+\b|\(\)|"
                   r"\b(GET|PUT|POST|DELETE|PATCH)\b|\bW-[0-9a-f]{8}\b|[{}<>]|=>|==")

# Why code put a change to the director, said without jargon. Matched against swarm/urgency.py's reasons.
WHY = [("secrets", "It handles a secret, such as your token."),
       ("removes a safety check", "It takes out a safety check on a design."),
       ("safety limit", "It changes a safety limit on power, current or heat."),
       ("every test runs under", "It changes what every test runs under."),
       ("may do without asking", "It changes what the swarm is allowed to do without asking you."),
       ("removes a check", "It takes out something that checks a design."),
       ("limit or threshold", "It changes a limit that designs are checked against."),
       ("power, current, thermal", "It touches the safety checks on power, current or heat."),
       ("edits an existing test", "It changes an existing test."),
       ("deletes a test", "It removes a test."),
       ("skip", "It turns a test off."),
       ("ruler", "It changes how the swarm's own work is measured."),
       ("cannot be undone", "It changes stored data in a way that cannot be undone."),
       ("tray code", "It removes code you said to keep."),
       ("users' ideas", "It touches your ideas or your local data."),
       ("installed or run", "It changes what gets installed on your computer."),
       ("outside the repo", "It reaches outside Gadget Forge: an install, a download or a publish."),
       ("outside service", "It adds a connection to an outside service."),
       ("not fully verified", "Part of it could not be checked on this computer."),
       ("fast sample", "Only a sample of the tests was run."),
       ("failed", "It has failed several times already."),
       ("revert limit", "Too many recent changes to this part had to be undone."),
       ("could not be read", "Part of the change could not be inspected.")]
NEEDS = {"mac": "this Mac's own tools", "live": "the network and your token", "bench": "you at the bench"}


def plain(text, limit, what="this line"):
    """None when the text is fit to show the director, otherwise why not. Used to refuse a submission."""
    text = (text or "").strip()
    if not text:
        return f"{what} is empty"
    if len(text) > limit:
        return f"{what} is {len(text)} characters; the limit is {limit}. Say less."
    found = CODEY.search(text)
    if found:
        return (f"{what} must be in plain words for someone who will not read the code: no file names, paths, "
                f"function or field names, HTTP verbs or item ids (found '{found.group(0)}')")
    return None


def why_asked(item):
    out = []
    for reason in item.get("urgencyReasons", []):
        said = next((plain_ for key, plain_ in WHY if key in reason), None) or "Code could not class it as low risk."
        if said not in out:
            out.append(said)
    return out


def facts(item):
    """What code knows about an ask. Nothing here comes from an agent."""
    last = item.get("lastCheck") or {}
    checked, unchecked = [], []
    total = re.search(r"PASS (\d+) tests", last.get("summary") or "")
    if last.get("verdict") == "pass" and total:
        checked.append(f"All {total.group(1)} automatic tests pass with this change in place.")
    elif last.get("verdict") == "fault" and last.get("unavailable"):
        checked.append("Every test that can run on this computer passes with this change in place.")
    if any(e.get("kind") == "fails_before_build" for e in item.get("evidence", [])):
        checked.append("Its own test failed before the change and passes with it.")
    for u in last.get("unavailable", []):
        unchecked.append(f"Its own test needs {NEEDS.get(u.split(':')[-1], u.split(':')[-1])}, so it has not been run.")
    if item["element"] == "viewer":
        unchecked.append("Nobody has looked at the page in a browser.")
    if item["element"] == "shell" and not any(e.get("kind") in ("bench", "print") for e in item.get("evidence", [])):
        unchecked.append("Nothing has been printed or tried at the bench.")
    return {"why": why_asked(item), "checked": checked, "notChecked": unchecked,
            "filesChanged": len(item.get("files", [])), "undo": "One click undoes it afterwards."}


# -- what the Examiner writes ------------------------------------------------------------------------------

def check_card(card, question=False):
    """Validate a card. Returns (clean card, None) or (None, why it was refused)."""
    card, out = card or {}, {}
    problem = plain(card.get("headline"), 140, "headline")
    if problem:
        return None, problem
    out["headline"] = card["headline"].strip()
    if question:
        return _check_options(card, out)
    for key, limit, most in (("does", 200, 3), ("unasked", 200, 3)):
        lines = [str(x).strip() for x in (card.get(key) or []) if str(x).strip()]
        if len(lines) > most:
            return None, f"{key}: at most {most} lines"
        for n, line in enumerate(lines):
            problem = plain(line, limit, f"{key}[{n}]")
            if problem:
                return None, problem
        out[key] = lines
    if not out["does"]:
        return None, "does: say in one to three lines what changes for the person using Gadget Forge"
    for key in ("if_yes", "if_no", "look_at"):
        problem = plain(card.get(key), 220, key)
        if problem:
            return None, problem
        out[key] = card[key].strip()
    if card.get("recommend") not in ("approve", "reject", "your_call"):
        return None, "recommend must be approve, reject or your_call"
    problem = plain(card.get("because"), 220, "because")
    if problem:
        return None, problem
    out.update({"recommend": card["recommend"], "because": card["because"].strip()})
    return out, None


def _check_options(card, out):
    options = card.get("options") or []
    if not 2 <= len(options) <= 4:
        return None, "a question needs two to four options to choose from"
    out["options"] = []
    for n, o in enumerate(options):
        o = o if isinstance(o, dict) else {}
        for key, limit in (("label", 60), ("means", 200)):
            problem = plain(o.get(key), limit, f"options[{n}].{key}")
            if problem:
                return None, problem
        out["options"].append({"label": o["label"].strip(), "means": o["means"].strip()})
    rec = card.get("recommended")
    if rec is not None and not (isinstance(rec, int) and 0 <= rec < len(options)):
        return None, "recommended is the position of the option you would choose, or left out"
    problem = plain(card.get("because"), 220, "because") if rec is not None else None
    if problem:
        return None, problem
    out.update({"recommended": rec, "because": (card.get("because") or "").strip()})
    return out, None


def check_plain_line(entry):
    """A landed item said in one sentence for the brief. Returns (clean, None) or (None, why)."""
    entry = entry or {}
    problem = plain(entry.get("plain"), 160, "plain")
    if problem:
        return None, problem
    if entry.get("notice") not in NOTICE:
        return None, f"notice must be one of {list(NOTICE)}: who would notice the change"
    step = entry.get("roadmap_step")
    if step is not None and not (isinstance(step, int) and 0 < step < 200):
        return None, "roadmap_step is the number of the step in swarm/plan/roadmap.md, or left out"
    return {"plain": entry["plain"].strip(), "notice": entry["notice"], "step": step}, None


# -- the roadmap, as progress ------------------------------------------------------------------------------

def roadmap(path=None):
    """[{title, steps: [{n, title}]}] read from swarm/plan/roadmap.md: `## N. Section` and `N. **Step title**`."""
    f = Path(path or ROOT / "swarm" / "plan" / "roadmap.md")
    out = []
    if not f.exists():
        return out
    for line in f.read_text().splitlines():
        if line.startswith("The goal:") and out and not out[-1].get("goal"):
            out[-1]["goal"] = line[len("The goal:"):].strip()
        section = re.match(r"##\s+\d+\.\s+(.*)", line)
        step = re.match(r"(\d+)\.\s+(.*)", line)
        if section:
            out.append({"title": section.group(1).strip(), "steps": []})
        elif step and out:
            bold = re.match(r"\*\*(.+?)\*\*", step.group(2))
            title = bold.group(1) if bold else re.split(r"[.:(;]| so | are | hold | become ", step.group(2))[0]
            title = re.sub(r"`[^`]*`\s*(and\s*)?", "", title).strip(" .,:*`")
            out[-1]["steps"].append({"n": int(step.group(1)), "title": (title[:1].upper() + title[1:])[:44],
                                     "done": "[done" in line})      # `[done ...]` on the line: finished outside the queue
    return out


def _step_state(items):
    if not items:
        return "not started"
    if any(i["status"] in ("awaiting_director", "blocked") for i in items):
        return "waiting on you"
    if any(i["status"] in queue.IN_FLIGHT for i in items):
        return "in progress"
    if any(i["status"] in LANDED for i in items):
        return "landed"
    return "not started"


# -- the brief ---------------------------------------------------------------------------------------------

def brief(db, since=None, at=None):
    """What happened since the director last caught up. Counted by code from the queue and the turn log."""
    at = at or queue.now()
    seen = (db.settings.find_one({"_id": "swarm"}) or {}).get("lastSeenAt")
    since = since or seen
    items = [i for i in db.work_items.find() if i.get("kind") not in ("plan", "catchup")
             and (i.get("release") or {}).get("reason") not in ("needs_split", "planned", "caught_up")]

    def after(t):
        return since is None or (t is not None and queue._aware(t) > queue._aware(since))
    landed = sorted((i for i in items if i["status"] in LANDED and after(i.get("updatedAt"))), key=lambda i: i["updatedAt"])
    undone = [i for i in items if i["status"] == "reverted" and after(i.get("updatedAt"))]
    turns = [t for t in db.swarm_turns.find() if after(t.get("startedAt"))]

    def line(i):
        return {"id": i["_id"], "text": i.get("plain") or i["title"], "isPlain": bool(i.get("plain")),
                "flags": [next((p for k, p in WHY if k in f), f.split(": ", 1)[-1]) for f in i.get("flags") or []],
                "appliedBy": "you" if any(d["who"] == "director" and d["what"] == "approved" for d in i.get("decisions", []))
                else "code"}
    by_step = {}
    for i in items:
        if i.get("step"):
            by_step.setdefault(i["step"], []).append(i)
    sections = [{"title": s["title"], "goal": s.get("goal"),
                 "steps": [{**st, "state": "landed" if st.get("done") else _step_state(by_step.get(st["n"], []))}
                           for st in s["steps"]]} for s in roadmap()]
    ever = sorted((i for i in items if i["status"] in LANDED and i.get("notice") == "user" and i.get("plain")),
                  key=lambda i: i["updatedAt"], reverse=True)
    return {"since": since, "at": at,
            "counts": {"landed": len(landed), "undone": len(undone), "turns": len(turns),
                       "decisions": sum(1 for i in items if i["status"] == "awaiting_director"
                                        or (i["status"] == "blocked" and i.get("kind") == "question")),
                       "stuck": sum(1 for i in items if i["status"] == "blocked" and i.get("kind") != "question"),
                       "waiting": sum(1 for i in items if i["status"] in queue.IN_FLIGHT)},
            "costEstimateUsd": round(sum(t.get("costEstimateUsd") or 0 for t in turns), 2),
            "youWouldNotice": [line(i) for i in landed if i.get("notice") == "user"],
            "behindTheScenes": [line(i) for i in landed if i.get("notice") != "user"],
            "undone": [line(i) for i in undone], "roadmap": sections,
            "canNow": [i["plain"] for i in ever][:8],
            "landedEver": {"user": len(ever), "all": sum(1 for i in items if i["status"] in LANDED)}}


def mark_seen(db, at=None):
    db.settings.update_one({"_id": "swarm"}, {"$set": {"lastSeenAt": at or queue.now()}}, upsert=True)
