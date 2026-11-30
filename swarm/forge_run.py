"""One unattended forge of one project, saved whole.

This is the first step of an epoch: the crew forges a project from its title and description alone, with a test
user standing in for the customer, and the swarm only watches. Nothing here changes Gadget Forge.

    run(db, project)  -> the run's record, also written to data/swarm/runs/<runId>/record.json

What is kept is the end result, never the journey: the design's files as the gates left them, what the customer
was asked and told (that is Steve's output), and one record of how it ended. Tool calls, retries and session
logs are not copied into the run.
"""
import hashlib
import json
import re
import shutil
import uuid
from pathlib import Path

from forge import gitops, ledger, parts, thread
from forge.runner import Runner

from .gate import GATE

ROOT = Path(__file__).resolve().parent.parent
from forge import paths as _paths
RUNS = _paths.data() / "swarm" / "runs"
TEST_USER = "test-user"                 # the swarm's forges never touch a real user's ideas or settings
BENCH = {"boardId": "board-nano", "breadboardId": "bb-830", "printerId": "generic-220"}
MAX_TURNS = 12
IDLE_TURNS = 3                          # turns in a row that change nothing before the run is called blocked
ENDED = ("done", "failed", "cancelled")
PERSONA = ("You are a hobbyist with no electronics background. You own an Arduino Nano, a full-size solderless "
           "breadboard, a 3D printer and a USB cable, and you are happy to buy a few inexpensive parts. You want the "
           "gadget you asked for and nothing more.")


def projects():
    """The projects file, by id."""
    import yaml
    return {p["id"]: p for p in yaml.safe_load((ROOT / "swarm" / "projects.yaml").read_text())["projects"]}


def records():
    """Every saved run, newest first, without the file hashes."""
    out = []
    for f in sorted(RUNS.glob("*/record.json"), reverse=True) if RUNS.exists() else []:
        r = json.loads(f.read_text())
        out.append({k: v for k, v in r.items() if k != "files"} | {"fileCount": len(r.get("files", {}))})
    return out


def idea_text(project):
    """The whole prompt the crew gets: a title and a description. Nothing about how anyone built it."""
    title, desc = str(project["title"]).strip(), str(project.get("description") or "").strip()
    return f"{title}. {desc}".strip() if desc else title


def test_user_prompt(persona, idea, messages):
    said = "\n".join(f"{'You' if m['role'] == 'user' else 'Gadget Forge'}: {m['text']}" for m in messages
                     if m.get("role") in ("user", "assistant"))[-6000:]
    return (f"{persona}\n\nYou asked Gadget Forge for this:\n{idea}\n\nThe conversation so far:\n{said}\n\n"
            "Reply to Gadget Forge's last message as this person would, in one to three plain sentences. If it asks "
            "you to choose, choose. If it asks something you would not know, say you do not know and that it should "
            "decide. If it asked nothing, reply only: Carry on. Write the reply and nothing else.")


def choices_prompt(persona, idea, off):
    """What the test user is asked when the crew offers design choices."""
    rows = []
    for d in off["decisions"]:
        rows.append(f"{d['id']}: {d['question']}")
        cost = lambda o: "cost unknown" if o.get("extra_cost_cad") is None else f"+${o['extra_cost_cad']:.2f}"
        rows += [f"  - {o['id']}: {o['name']}. {o['line']} ({cost(o)}, size {o.get('size', 'same')})" for o in d["options"]]
    return (f"{persona}\n\nYou asked for this gadget:\n{idea}\n\nThe designers offer you these choices. Pick one option for each, as "
            "you would for yourself, given what you already own. Your picks are final for this design: you cannot change them later.\n\n" + "\n".join(rows) + "\n\nAnswer with JSON only, mapping each decision id to the option id "
            'you pick, for example {"power": "usb"}.')


def fixed_picks(project, off):
    """A benchmark project fixes what the user wants where it matters for comparing epochs (its `picks`, by what an
    option sets, e.g. {power: usb, seen_from: front}). Returns {decision id: option id} for the decisions it fixes."""
    want = project.get("picks") or {}
    out = {}
    for d in off["decisions"]:
        for o in d["options"]:
            sets = {k: v for k, v in (o.get("sets") or {}).items() if v is not None}
            if any(k in sets for k in want) and all(sets.get(k) == v for k, v in want.items() if k in sets):
                out[d["id"]] = o["id"]
                break
    return out


def _parse_picks(answer, off):
    """The test user's picks from its answer, and the decisions it did not answer validly, which get the crew's
    recommended option. Returns (picks, defaulted); a default is recorded, never hidden."""
    got = {}
    for m in re.finditer(r"\{[^{}]*\}", answer or ""):
        try:
            got.update({str(k): str(v) for k, v in json.loads(m.group(0)).items()})
        except ValueError:
            continue
    picks, defaulted = {}, []
    for d in off["decisions"]:
        if got.get(d["id"]) in [o["id"] for o in d["options"]]:
            picks[d["id"]] = got[d["id"]]
        else:
            picks[d["id"]], defaulted = off["recommended"][d["id"]], defaulted + [d["id"]]
    return picks, defaulted


def _progress(db, job, slug):
    """A fingerprint of everything a turn can move: gate tries and results, and the parts asked for."""
    tries = db.actions.count_documents({"jobId": job["_id"], "kind": "gate", "status": {"$in": ["verified", "failed"]}})
    asked = db.part_requests.count_documents({"userId": TEST_USER, "slug": slug})
    return (tuple(g.get("status") for g in job["gates"]), tries, asked, job["status"])


def project_slug(db, project):
    """The one idea a project's forges all go to. Before versions each forge made its own idea (plant-buddy-...,
    -2, -3); the newest of those that landed becomes the project's idea, so its card carries on, and the others are
    folded into it: hidden from the home page, kept in git, listed as its earlier versions."""
    pid = project["id"]
    mine = [r for r in reversed(records()) if (r.get("project") or {}).get("id") == pid and r.get("slug")]   # oldest first
    landed = [r for r in mine if db.ideas.find_one({"userId": TEST_USER, "slug": r["slug"], "archived": {"$ne": True}})]
    if db.ideas.find_one({"userId": TEST_USER, "slug": pid}):
        keep = pid
    elif landed:
        keep = landed[-1]["slug"]
    else:
        return pid
    idea = db.ideas.find_one({"userId": TEST_USER, "slug": keep}) or {}
    if not idea.get("versions"):                 # number the forges that landed before versions existed
        seen, versions = set(), []
        for r in landed:
            i = db.ideas.find_one({"userId": TEST_USER, "slug": r["slug"]})
            if r["slug"] in seen or not i:
                continue
            seen.add(r["slug"])
            versions.append({"n": len(versions) + 1, "sha": i.get("mainSha"), "jobId": r.get("jobId"), "slug": r["slug"],
                             "kind": "earlier forge", "runId": r["runId"], "ts": r.get("endedAt")})
        if versions:
            db.ideas.update_one({"_id": idea["_id"]}, {"$set": {"versions": versions, "version": len(versions)}})
    for r in mine:
        if r["slug"] != keep:
            db.ideas.update_one({"userId": TEST_USER, "slug": r["slug"]},
                                {"$set": {"archived": True, "versionOf": keep}, "$setOnInsert": {"status": "earlier forge"}},
                                upsert=True)
    return keep


def _mine(db, slug):
    return [m for m in thread.queued(db, by="swarm") if m["userId"] == TEST_USER and m["slug"] == slug]


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _save(run_id, db, project, slug, job, status, turns, asked, started):
    """Copy the design as it stands and write the record. -> the record."""
    out = RUNS / run_id
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    if slug:
        src = gitops.design_dir(TEST_USER, slug)
        if src.exists():
            shutil.copytree(src, out / "design", dirs_exist_ok=True)
            files = {str(p.relative_to(out)): _hash(p) for p in sorted((out / "design").rglob("*")) if p.is_file()}
    said = [{"role": m["role"], "source": m["source"], "text": m["text"]} for m in thread.messages(db, TEST_USER, slug)
            if m.get("role") in ("user", "assistant")] if slug else []
    (out / "conversation.json").write_text(json.dumps(said, indent=1))
    gates = []
    for g in (job or {}).get("gates", []):
        tries = db.actions.count_documents({"jobId": job["_id"], "gateId": g["gateId"], "kind": "gate",
                                            "status": {"$in": ["verified", "failed"]}})
        last = db.actions.find_one({"jobId": job["_id"], "gateId": g["gateId"], "kind": "gate"}, sort=[("ts", -1)])
        gates.append({"gate": g["gateId"], "role": g.get("role"), "status": g.get("status"), "attempts": tries,
                      "output": (last or {}).get("output")})
    asked_parts = [{"what": r["what"], "status": r["status"], "partId": r.get("partId"), "reason": r.get("reason")}
                   for r in db.part_requests.find({"userId": TEST_USER, "slug": slug}).sort("ts", 1)] if slug else []
    cost = sum((r.get("costEstimateUsd") or 0) for r in db.runs.find({"userId": TEST_USER, "startedAt": {"$gte": started}}))
    last_word = next((m["text"] for m in reversed(said) if m["role"] == "assistant"), None)
    record = {"runId": run_id, "project": project, "idea": idea_text(project), "slug": slug, "lastWord": last_word,
              "jobId": str(job["_id"]) if job else None, "status": status, "gates": gates, "turns": turns,
              "questions": asked, "parts": asked_parts, "costEstimateUsd": round(cost, 2),
              "startedAt": started.isoformat(), "endedAt": ledger.now().isoformat(), "files": files}
    (out / "record.json").write_text(json.dumps(record, indent=1))
    return record


def run(db, project, runner=None, turn=None, ask_user=None, persona=PERSONA, max_turns=MAX_TURNS):
    """Forge `project` ({id, title, description, ...}) with nobody present. `turn(db, slug, msgs)` runs one crew
    turn and `ask_user(prompt)` gets one answer from the test user; tests pass their own."""
    runner = runner or Runner(lambda: db, user=TEST_USER)
    turn = turn or (lambda d, slug, msgs: runner._run(d, slug, msgs, unattended=True))
    ask_user = ask_user or runner.ask_test_user
    run_id = f"{ledger.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    if not GATE.try_swarm(f"forge {project.get('id') or project['title']}"):
        return {"runId": None, "status": "busy", "reason": "another session is running or a person is waiting"}
    started, slug, job, turns, asked, status, pinned = ledger.now(), None, None, 0, [], None, None
    seen, idle = None, 0
    try:
        saved = db.settings.find_one({"_id": TEST_USER}) or {}
        db.settings.update_one({"_id": TEST_USER}, {"$set": {k: v for k, v in BENCH.items() if not saved.get(k)} or {"_seen": True}},
                               upsert=True)
        idea = idea_text(project)
        if project.get("id"):                     # each project is one idea: a rerun is its next version, same card
            from forge import session
            begun = session.start(db, idea, TEST_USER, slug=project_slug(db, project), fresh=True)
            slug, pinned = begun["slug"], begun["jobId"]
            thread.queue(db, TEST_USER, slug, by="swarm", text=f"{idea}\n\nThis design is already started: its job is {pinned} (idea {slug}). Call "
                                              f"forge_brief(\"{pinned}\") and work its gates. Do not call forge_start: any other "
                                              f"design or change you start is closed.")
            pending, at = _mine(db, slug), slug
        else:
            thread.queue(db, TEST_USER, thread.NEW_IDEA, idea, by="swarm")
            pending, at = _mine(db, thread.NEW_IDEA), thread.NEW_IDEA
        while True:
            if turns >= max_turns:
                status = "stalled"
                break
            turn(db, at, pending)
            turns += 1
            if slug is None:
                first = db.jobs.find_one({"createdBy": TEST_USER, "createdAt": {"$gte": started}}, sort=[("createdAt", 1)])
                if not first:
                    status = "no_job"            # the crew never started a design
                    break
                slug, at = first["ideaSlug"], first["ideaSlug"]
            if pinned:                              # the job this forge started is the only one it follows
                from bson import ObjectId
                job = db.jobs.find_one({"_id": ObjectId(pinned)})
                others = list(db.jobs.find({"createdBy": TEST_USER, "createdAt": {"$gte": started}, "_id": {"$ne": job["_id"]},
                                            "status": {"$nin": list(ENDED)}}))
            else:
                job = db.jobs.find_one({"createdBy": TEST_USER, "ideaSlug": slug}, sort=[("createdAt", -1)])
                others = list(db.jobs.find({"createdBy": TEST_USER, "createdAt": {"$gte": started}, "ideaSlug": {"$ne": slug},
                                            "status": {"$nin": list(ENDED)}}))
            if others:                              # the crew started a second design: not allowed, closed and recorded
                from forge import session
                for o in others:
                    session.cancel(db, str(o["_id"]))
                asked.append({"asked": "the crew started another design", "answered": ", ".join(o["ideaSlug"] for o in others)})
            if job["status"] in ENDED:
                status = job["status"]
                break
            now = _progress(db, job, slug)
            idle = idle + 1 if now == seen else 0
            seen = now
            if idle >= IDLE_TURNS:
                status = "blocked"               # the crew has stopped moving; more turns would only repeat it
                break
            last_run = db.runs.find_one({"userId": TEST_USER, "slug": slug, "kind": {"$ne": "part_fetch"}}, sort=[("startedAt", -1)])
            if last_run and last_run.get("status") == "error":
                status = "error"
                break
            if job["status"] == "awaiting_choices":                 # the crew offered options: the test user picks
                from forge import session
                off = session.offered_choices(db, str(job["_id"]))
                fixed = fixed_picks(project, off)
                open_ = {**off, "decisions": [d for d in off["decisions"] if d["id"] not in fixed]}
                picked, defaulted = _parse_picks(ask_user(choices_prompt(persona, idea, open_)), open_) if open_["decisions"] else ({}, [])
                picked.update(fixed)
                session.choose(db, str(job["_id"]), picked, "the test user", defaulted=defaulted)
                asked.append({"asked": "; ".join(d["question"] for d in off["decisions"])[:600],
                              "answered": "; ".join(f"{k}: {v}" for k, v in picked.items())[:600],
                              "fixed_by_the_project": sorted(fixed), "fell_back_to_the_crews_pick": defaulted})
            pending = _mine(db, slug)                               # for example: a part was found, carry on
            if not pending:
                said = thread.messages(db, TEST_USER, slug)
                answer = ask_user(test_user_prompt(persona, idea, said)) or "Carry on."
                last = next((m["text"] for m in reversed(said) if m.get("role") == "assistant"), "")
                asked.append({"asked": last[:600], "answered": answer[:600]})
                thread.queue(db, TEST_USER, slug, answer, by="swarm")
                pending = _mine(db, slug)
        for r in parts.open_requests(db, TEST_USER, slug) if slug else []:      # nothing is left waiting
            parts.give_up(db, r["_id"], "the forge ended before this part was looked for")
        record = _save(run_id, db, project, slug, job, status, turns, asked, started)
        if job and job["status"] not in ENDED:                                  # an unfinished job is not left open
            from forge import session
            session.cancel(db, str(job["_id"]))
        return record
    except Exception as e:                       # a broken run is still a result: saved, with why, and its job closed
        import traceback
        asked.append({"asked": "the forge loop stopped", "answered": f"{type(e).__name__}: {e}"[:600],
                      "where": traceback.format_exc()[-1200:]})
        record = _save(run_id, db, project, slug, job, "error", turns, asked, started)
        if job and job["status"] not in ENDED:
            from forge import session
            session.cancel(db, str(job["_id"]))
        return record
    finally:
        GATE.release()
