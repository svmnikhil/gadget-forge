"""Read models shared by the viewer and the plugin, so both say the same thing about a job or an idea.

- stale_gates: a verified gate whose dependencies (catalogue, method) changed since it was verified.
- job_state:   what a job really is now: running, stalled, waiting for merge, stale, landed, discarded.
- overview:    per idea: what is on main and what change is pending.
- summary:     the change summary shown above Merge and returned by forge_merge.
"""
import json
import re
import os
import subprocess
from datetime import timedelta

from . import gitops, hashes, ledger

OPEN = ("queued", "running", "awaiting_choices", "awaiting_merge", "merge_approved", "merging")
GATE_NAMES = {"goal_spec": "Goal spec", "physics_calcs": "Physics", "electrical_bench": "Electrical", "firmware_bench": "Firmware",
              "mechanical_bench": "Mechanical", "merge_review": "Merge review"}
SYSTEM_NAMES = {"catalogue": "the parts catalogue", "method": "the gate rules", "printer": "your printer"}


def stall_after():
    return timedelta(hours=float(os.environ.get("GF_STALL_HOURS", "2")))


class _Hashes:
    """Current system hashes, computed once per request."""
    def __init__(self):
        self._c = {}

    def get(self, name):
        if name not in self._c:
            self._c[name] = {"catalogue": hashes.catalogue_hash, "method": hashes.method_hash}.get(name, lambda: None)()
        return self._c[name]


def stale_gates(db, job, cur=None):
    """Verified gates whose recorded system hashes no longer match today's. KiCad is dormant and skipped."""
    cur = cur or _Hashes()
    out = []
    for g in job["gates"]:
        if g.get("status") != "verified" or g.get("check") == "human":
            continue
        row = db.actions.find_one({"jobId": job["_id"], "gateId": g["gateId"], "kind": "gate", "passed": True},
                                  sort=[("ts", -1)])
        stored = (row or {}).get("systemHashes") or {}
        changed = [k for k, v in stored.items() if k != "kicad" and cur.get(k) is not None and cur.get(k) != v]
        if changed:
            out.append({"gate": g["gateId"], "changed": changed,
                        "why": "changed since this gate passed: " + ", ".join(SYSTEM_NAMES.get(c, c) for c in changed)})
    return out


def last_activity(db, job):
    a = db.actions.find_one({"jobId": job["_id"]}, sort=[("ts", -1)])
    m = db.messages.find_one({"jobId": job["_id"]}, sort=[("ts", -1)])
    ts = [ledger._aware(x["ts"]) for x in (a, m) if x and x.get("ts")] + [ledger._aware(job["createdAt"])]
    return max(ts)


def job_state(db, job, cur=None, active_run=False):
    """The state a person should see, with a one-line label."""
    st = job["status"]
    stale = stale_gates(db, job, cur)
    last = last_activity(db, job)
    stalled = st in ("queued", "running") and not active_run and ledger.now() - last > stall_after()
    if st == "done":
        label = "landed on main" + (" · stale" if stale else "")
    elif st in ("cancel", "cancelled"):
        label = "discarded"
    elif st == "failed":
        label = "stopped: a gate failed four times"
    elif stalled:
        label = "stalled: no progress since " + last.strftime("%b %d %H:%M UTC")
    elif st == "awaiting_choices":
        label = "waiting for your choices"
    elif st == "awaiting_merge":
        label = "stale: re-run before merging" if stale else "waiting for your merge review"
    else:
        label = "working" if st == "running" else st.replace("_", " ")
    return {"status": st, "stale": stale, "stalled": stalled, "lastActivity": last.isoformat(), "label": label,
            "open": st in OPEN and not stalled,
            "canMerge": st == "awaiting_merge" and not stale and not stalled}


NAME_MAX = 24
_FILLER = re.compile(r"^(?:(?:i|we)\s+(?:want|need|would like)(?:\s+to\s+(?:build|make|design))?|(?:build|make|design)(?:\s+me)?|"
                     r"ok(?:ay)?\s+so|so|please|hey)\b[\s,:-]*", re.I)
_ARTICLE = re.compile(r"^(?:an?|the|my|some|like\s+an?)\s+", re.I)
_CUT = re.compile(r"\s*(?:[:,;.(!?]|\s[-–—]\s|\b(?:that|which|who|with|for|to|so|where|when|because|using|on|in|under|and)\b).*$", re.I)


def short_name(text):
    """A name that fits on a card: the crew's name for the gadget when it gave one, else the first words of the idea
    before its first clause, at most three words and NAME_MAX characters, cut at a word."""
    t = " ".join(str(text or "").split())
    for _ in range(3):
        t = _ARTICLE.sub("", _FILLER.sub("", t)).strip()
    head = _CUT.sub("", t).strip() or t
    words = head.split()[:3]
    while words and len(" ".join(words)) > NAME_MAX:
        words.pop()
    name = " ".join(words) or head[:NAME_MAX].rstrip()
    return (name[:1].upper() + name[1:]) if name else "Untitled gadget"


def branch_json(job, rel):
    raw = _branch_file(job, rel)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def overview(db, user, active_slugs=()):
    """One entry per idea, newest first: the design on main and the change waiting for the user."""
    cur = _Hashes()
    ideas = {i["slug"]: i for i in db.ideas.find({"userId": user})}
    out = {}
    for j in db.jobs.find({"createdBy": user}).sort("createdAt", 1):
        e = out.setdefault(j["ideaSlug"], {"slug": j["ideaSlug"], "title": j["prompt"], "jobs": 0, "pending": None,
                                           "stalled": 0, "main": None})
        e["jobs"] += 1
        e["updated"] = j["createdAt"]
        e["gates"] = [g["status"] for g in j["gates"]]
        s = job_state(db, j, cur, active_run=j["ideaSlug"] in active_slugs)
        if j["status"] == "done":
            e["main"] = {"jobId": str(j["_id"]), "stale": bool(s["stale"]), "label": s["label"]}
        elif s["stalled"]:
            e["stalled"] += 1
        elif s["open"]:
            e["pending"] = {"jobId": str(j["_id"]), "status": j["status"], "label": s["label"], "stale": bool(s["stale"]),
                            "prompt": j["prompt"]}
    for slug in [s for s, i in ideas.items() if i.get("archived")]:
        out.pop(slug, None)                     # an earlier forge of a project, folded into the project's card
    for slug, e in out.items():
        i = ideas.get(slug)
        e["onMain"] = i is not None
        e["version"] = (i or {}).get("version") or (1 if i else None)
        e["earlier"] = [a["slug"] for a in ideas.values() if a.get("versionOf") == slug]
        e["title"] = (i or {}).get("summary") or e["title"]
        e["name"] = (i or {}).get("name")        # set when a version lands; until then the card names it
        if e["main"] is None and i is not None:
            e["main"] = {"jobId": None, "stale": False, "label": "on main"}
    return json.loads(json.dumps(sorted(out.values(), key=lambda e: e["updated"], reverse=True), default=str))


def _branch_file(job, rel):
    path = f"ideas/{job['createdBy']}/{job['ideaSlug']}/{rel}"
    r = subprocess.run(["git", "show", f"{job['branch']}:{path}"], cwd=gitops.repo(), capture_output=True)
    return r.stdout if r.returncode == 0 else None


def summary(db, job):
    """What a merge would land: what changed, what is proven, what is not, what is stale, what reviewers flagged."""
    s = job_state(db, job)
    gates = []
    for g in job["gates"]:
        tries = db.actions.count_documents({"jobId": job["_id"], "gateId": g["gateId"], "kind": "gate",
                                            "status": {"$in": ["verified", "failed"]}})
        gates.append({"gate": g["gateId"], "status": g.get("status"), "attempts": tries,
                      "name": GATE_NAMES.get(g["gateId"], g["gateId"])})
    proven, not_proven = [], []
    wiring, sketch = _branch_file(job, "phase-5/checks.json"), _branch_file(job, "phase-5/firmware/checks.json")
    for raw in (wiring, sketch):                 # the wiring gate's checks, then the firmware gate's
        if not raw:
            continue
        c = json.loads(raw)
        proven += [x["title"] for x in c.get("checks", []) if x.get("ok")]
        failed = [x["title"] for x in c.get("checks", []) if not x.get("ok")]
        not_proven += [f"failing: {t}" for t in failed] + list(c.get("not_checked", []))
    if wiring and not sketch:
        not_proven.append("the firmware: not written or checked yet")
    spec = _branch_file(job, "phase-1/goalspec.json")
    intent = json.loads(spec).get("intent") if spec else None
    not_proven += ["the real circuit on your bench (Bring-up measurements)"]
    findings = []
    for r in db.reviews.find({"jobId": job["_id"]}).sort("ts", 1):
        for f in r.get("findings", []):
            if f.get("severity") == "blocking":
                findings.append({"gate": r["gateId"], "claim": f.get("claim"), "evidence": f.get("evidence")})
    return {"jobId": str(job["_id"]), "slug": job["ideaSlug"], "kind": job.get("kind"), "change": job["prompt"],
            "intent": intent, "state": s["label"], "canMerge": s["canMerge"], "stale": s["stale"], "stalled": s["stalled"],
            "gates": gates, "proven": proven, "notProven": not_proven, "blockingFindings": findings,
            "reviewMode": "shadow: findings are shown, they do not block"}
