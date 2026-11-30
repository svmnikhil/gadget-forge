"""The database's shape, versioned with the code, applied on every boot.

A `meta` collection stores the schema version. Each migration is idempotent and ordered; `ensure()`
applies whatever is pending and records it, so a `git pull` that brings a new collection, validator
or index updates the database the next time the plugin or viewer starts. This is the single source
of truth for local MongoDB and Atlas alike (scripts/setup_atlas.py just calls it).

Before anything is applied to a database that already holds data, the collections are exported to
data/backup-<version>-<time>/ as JSON lines, so no migration can silently eat history.
"""
import json
import sys
import time
from pathlib import Path

from bson import json_util
from pymongo import ASCENDING

from . import paths

ROOT = Path(__file__).resolve().parent.parent

VALIDATORS = {
    "jobs": {"$jsonSchema": {"bsonType": "object",
             "required": ["ideaSlug", "prompt", "createdBy", "status", "gates"],
             "properties": {
                 "status": {"enum": ["queued", "running", "awaiting_merge", "merge_approved", "merging",
                                     "done", "failed", "cancel"]},
                 "gates": {"bsonType": "array", "items": {"bsonType": "object",
                           "required": ["gateId", "check", "dependsOn", "status"],
                           "properties": {"status": {"enum": ["pending", "running", "verified", "failed"]}}}}}}},
    "actions": {"$jsonSchema": {"bsonType": "object",
                "required": ["jobId", "kind", "label", "status", "attempt", "ts"],
                "properties": {
                    "kind": {"enum": ["plan", "write", "tool_call", "gate", "commit"]},
                    "status": {"enum": ["pending", "sent", "verified", "failed"]}}}},
}


def _v1_collections_validators_indexes(db):
    existing = db.list_collection_names()
    for name in ["jobs", "actions", "learnings", "ideas", "settings"]:
        if name not in existing:
            db.create_collection(name, validator=VALIDATORS.get(name, {}))
        elif name in VALIDATORS:
            db.command("collMod", name, validator=VALIDATORS[name])
    db.jobs.create_index([("status", ASCENDING), ("leaseUntil", ASCENDING), ("createdAt", ASCENDING)], name="lease_queue")
    db.actions.create_index([("jobId", ASCENDING), ("gateId", ASCENDING), ("attempt", ASCENDING)], name="job_gate_attempt")
    db.actions.create_index([("jobId", ASCENDING), ("kind", ASCENDING), ("ts", ASCENDING)], name="job_kind_ts")
    db.learnings.create_index("ttlAt", expireAfterSeconds=0, name="ttl")


ACTIONS_V2 = {"$jsonSchema": {"bsonType": "object",
              "required": ["jobId", "kind", "label", "status", "attempt", "ts"],
              "properties": {
                  "kind": {"enum": ["plan", "write", "tool_call", "gate", "commit", "review", "spec"]},
                  "status": {"enum": ["pending", "sent", "verified", "failed"]}}}}


def _v2_reviews_shadow(db):
    if "reviews" not in db.list_collection_names():
        db.create_collection("reviews")
    db.reviews.create_index([("jobId", ASCENDING), ("gateId", ASCENDING)], name="job_gate")
    db.command("collMod", "actions", validator=ACTIONS_V2)


def _v3_cancelled_status(db):
    """session.cancel writes 'cancelled'; the v1 validator only allowed 'cancel', so the real
    mongod rejected every cancel with a validation error (mongomock ignores validators, which is
    why the tests never caught it). Widen the enum; both spellings stay legal for old docs."""
    import copy as _copy
    v = _copy.deepcopy(VALIDATORS["jobs"])
    v["$jsonSchema"]["properties"]["status"]["enum"] = [
        "queued", "running", "awaiting_merge", "merge_approved", "merging",
        "done", "failed", "cancel", "cancelled"]
    db.command("collMod", "jobs", validator=v)


def _v4_conversations(db):
    """The viewer owns the conversation: one message thread per idea, Claude Code runs, and the Claude Code
    session each idea resumes."""
    existing = db.list_collection_names()
    for name in ("messages", "runs", "claude_sessions"):
        if name not in existing:
            db.create_collection(name)
    db.messages.create_index([("userId", ASCENDING), ("slug", ASCENDING), ("ts", ASCENDING)], name="thread")
    db.messages.create_index([("role", ASCENDING), ("status", ASCENDING), ("ts", ASCENDING)], name="queue")
    db.runs.create_index([("userId", ASCENDING), ("slug", ASCENDING), ("startedAt", ASCENDING)], name="idea_runs")


SWARM_VALIDATORS = {
    "work_items": {"$jsonSchema": {"bsonType": "object",
                   "required": ["title", "element", "complexity", "source", "files", "acceptance", "status"],
                   "properties": {
                       "element": {"enum": ["catalogue", "goal_spec_physics", "electrical_firmware", "shell", "viewer",
                                            "platform", "corpus", "evaluation", "conductor"]},
                       "complexity": {"enum": ["hard", "standard", "routine"]},
                       "source": {"enum": ["plan", "gap", "check", "sentinel", "director", "handoff", "redteam", "split"]},
                       "urgency": {"enum": ["low", "high", None]},
                       "status": {"enum": ["queued", "designed", "examined", "preflight", "building", "checking",
                                           "awaiting_director", "applied", "observed", "done", "reverted", "released",
                                           "blocked"]},
                       "blockedOn": {"enum": ["director", "physical", "secret", "dependency", "budget", None]},
                       "files": {"bsonType": "array"},
                       "acceptance": {"bsonType": "object", "required": ["test", "environment", "source"],
                                      "properties": {"environment": {"enum": ["unit", "mac", "live", "bench"]}}}}}},
    "epochs": {"$jsonSchema": {"bsonType": "object", "required": ["hypothesis", "target", "items", "undone"]}},
    "graveyard": {"$jsonSchema": {"bsonType": "object",
                  "required": ["element", "approach", "whyItFailed", "evidence", "appliesTo"]}},
}


def _v5_swarm_queue(db):
    """The agent swarm's work queue (swarm/queue.py): items, epochs, the graveyard of dead approaches, and the
    per-element counters behind the revert brake (swarm/urgency.py). Adds collections only; touches no old data."""
    existing = db.list_collection_names()
    for name in ("work_items", "epochs", "graveyard", "swarm_counters"):
        if name not in existing:
            db.create_collection(name, validator=SWARM_VALIDATORS.get(name, {}))
        elif name in SWARM_VALIDATORS:
            db.command("collMod", name, validator=SWARM_VALIDATORS[name])
    db.work_items.create_index([("status", ASCENDING), ("createdAt", ASCENDING)], name="queue")
    db.work_items.create_index([("element", ASCENDING), ("status", ASCENDING)], name="element_status")
    db.work_items.create_index([("epoch", ASCENDING)], name="epoch")
    db.graveyard.create_index([("element", ASCENDING)], name="element")


def _v6_swarm_turns(db):
    """One record per swarm turn (swarm/supervisor.py): which agent, item and model, what it called, how it ended."""
    if "swarm_turns" not in db.list_collection_names():
        db.create_collection("swarm_turns")
    db.swarm_turns.create_index([("item", ASCENDING), ("startedAt", ASCENDING)], name="item_turns")
    db.swarm_turns.create_index([("status", ASCENDING), ("startedAt", ASCENDING)], name="status")


def _v7_requests(db):
    """A request (swarm/queue.request) is a work item with no files yet, so the validator no longer asks for one.
    v5 on a fresh database already uses the relaxed validator; this brings an earlier v5 into line."""
    db.command("collMod", "work_items", validator=SWARM_VALIDATORS["work_items"])


def _v8_director_page(db):
    """The director's page (plain-words decision cards, questions with options, the brief) reads four new optional
    fields on work items: `plain`, `notice`, `step` and `card`. Nothing is rewritten and nothing is removed: every
    item the swarm has made keeps its id, status, history, attempts, evidence, branch and acceptance test exactly.
    This only (a) gives items made before today an explicit empty `plain` and `card`, so 'has none yet' can be
    asked of the database, and code can fill them in later turns; (b) records which items predate the page; and
    (c) adds the index the brief sorts by. The JSON backup of every collection runs first, as for any migration."""
    if "work_items" not in db.list_collection_names():
        return
    for field in ("plain", "notice", "step", "card"):
        db.work_items.update_many({field: {"$exists": False}}, {"$set": {field: None}})
    db.work_items.update_many({"madeBefore": {"$exists": False}}, {"$set": {"madeBefore": "director-page"}})
    db.work_items.create_index([("updatedAt", ASCENDING)], name="updated")


def _v9_swarm_events(db):
    """The live feed behind the Swarm page (swarm/events.py): one small record per interaction, deleted by the
    database itself after seven days. Adds a collection and two indexes; touches no old data."""
    if "swarm_events" not in db.list_collection_names():
        db.create_collection("swarm_events")
    db.swarm_events.create_index([("at", ASCENDING)], name="expire", expireAfterSeconds=7 * 24 * 3600)
    db.swarm_events.create_index([("turn", ASCENDING)], name="turn")


JOB_STATUSES = ["queued", "running", "awaiting_choices", "awaiting_merge", "merge_approved", "merging", "done", "failed", "cancel", "cancelled"]


def _v10_awaiting_choices(db):
    """A job waits for the user's design choices: 'awaiting_choices' joins the job statuses the database accepts."""
    import copy as _copy
    v = _copy.deepcopy(VALIDATORS["jobs"])
    v["$jsonSchema"]["properties"]["status"]["enum"] = list(JOB_STATUSES)
    db.command("collMod", "jobs", validator=v)


MIGRATIONS = [
    (1, "collections, validators and indexes", _v1_collections_validators_indexes),
    (2, "reviews collection and review action kind (shadow reviewer)", _v2_reviews_shadow),
    (3, "jobs status enum includes cancelled", _v3_cancelled_status),
    (4, "conversation thread, Claude Code runs and sessions", _v4_conversations),
    (5, "agent swarm: work items, epochs, graveyard, revert counters", _v5_swarm_queue),
    (6, "agent swarm: turn log", _v6_swarm_turns),
    (7, "agent swarm: requests have no files yet", _v7_requests),
    (8, "director page: plain lines and cards on work items (adds fields, rewrites nothing)", _v8_director_page),
    (9, "agent swarm: live feed of interactions, kept seven days", _v9_swarm_events),
    (10, "jobs can wait for the user's design choices", _v10_awaiting_choices),
]
SCHEMA_VERSION = MIGRATIONS[-1][0]


def _backup(db, to_version):
    names = [n for n in db.list_collection_names() if not n.startswith("system.")]
    if not any(db[n].estimated_document_count() for n in names):
        return None
    out = paths.data() / f"backup-v{to_version}-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    for n in names:
        with open(out / f"{n}.jsonl", "w") as f:
            for doc in db[n].find():
                f.write(json.dumps(doc, default=json_util.default) + "\n")
    return out


def ensure(db):
    """Apply pending migrations in order. Safe to call on every start."""
    current = (db.meta.find_one({"_id": "schema"}) or {}).get("version", 0)
    pending = [m for m in MIGRATIONS if m[0] > current]
    if not pending:
        return current
    backup = _backup(db, pending[-1][0]) if current > 0 else None
    for version, title, fn in pending:
        print(f"[gadgetforge db] migrating to v{version}: {title}", file=sys.stderr, flush=True)
        fn(db)
        db.meta.update_one({"_id": "schema"}, {"$set": {"version": version, "title": title,
                                                        "appliedAt": time.strftime("%Y-%m-%dT%H:%M:%S")}}, upsert=True)
    if backup:
        print(f"[gadgetforge db] pre-migration backup in {backup}", file=sys.stderr, flush=True)
    return SCHEMA_VERSION
