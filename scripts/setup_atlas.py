"""One-time Atlas setup: collections, validators, indexes. `python -m scripts.setup_atlas`
(The same can be done through the Atlas MCP server; this file is the source of truth.)"""
import os

import forge  # noqa: F401  (loads .env)

from pymongo import ASCENDING, MongoClient
from pymongo.operations import SearchIndexModel

EMBED_DIMS = int(os.environ.get("EMBED_DIMS", "1024"))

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


def main():
    db = MongoClient(os.environ["MONGODB_URI"])[os.environ.get("MONGODB_DB", "forge")]
    existing = db.list_collection_names()
    for name in ["jobs", "actions", "learnings", "ideas"]:
        if name not in existing:
            db.create_collection(name, validator=VALIDATORS.get(name, {}))
        elif name in VALIDATORS:
            db.command("collMod", name, validator=VALIDATORS[name])
    db.jobs.create_index([("status", ASCENDING), ("leaseUntil", ASCENDING), ("createdAt", ASCENDING)], name="lease_queue")
    db.actions.create_index([("jobId", ASCENDING), ("gateId", ASCENDING), ("attempt", ASCENDING)], name="job_gate_attempt")
    db.actions.create_index([("jobId", ASCENDING), ("kind", ASCENDING), ("ts", ASCENDING)], name="job_kind_ts")
    db.learnings.create_index("ttlAt", expireAfterSeconds=0, name="ttl")
    if "learnings_vector" not in [i["name"] for i in db.learnings.list_search_indexes()]:
        db.learnings.create_search_index(SearchIndexModel(name="learnings_vector", type="vectorSearch",
            definition={"fields": [
                {"type": "vector", "path": "embedding", "numDimensions": EMBED_DIMS, "similarity": "cosine"},
                {"type": "filter", "path": "userId"}, {"type": "filter", "path": "gate"}]}))
    print("Atlas ready:", db.name, db.list_collection_names())


if __name__ == "__main__":
    main()
