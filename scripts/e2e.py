"""Full run without the UI: create a job, run the graph against Atlas, print the ledger.
`python -m scripts.e2e [--merge]`"""
import os
import sys

from langgraph.checkpoint.mongodb import MongoDBSaver
from pymongo import MongoClient

import forge
from forge import ledger
from runner.graph import build_graph
from runner.main import step
from runner.roles import ROLES, reflect

forge.require_config()
client = MongoClient(os.environ["MONGODB_URI"])
db = client[os.environ.get("MONGODB_DB", "forge")]
graph = build_graph(db, ROLES, MongoDBSaver(client, db_name=db.name, ttl=forge.CHECKPOINT_TTL_S), reflect=reflect)
prompt = "A simple flashlight with a toggle button to click ON/OFF. 500 lumens."
job_id = ledger.create_job(db, "flashlight-500", prompt, "demo")
print("job", job_id)
while db.jobs.find_one({"_id": job_id})["status"] in ("queued", "running"):
    step(db, graph, "e2e")
if "--merge" in sys.argv and db.jobs.find_one({"_id": job_id})["status"] == "awaiting_merge":
    db.jobs.update_one({"_id": job_id}, {"$set": {"status": "merge_approved"}})
    step(db, graph, "e2e")
job = db.jobs.find_one({"_id": job_id})
print("STATUS:", job["status"], [(g["gateId"], g["status"]) for g in job["gates"]])
for a in db.actions.find({"jobId": job_id}).sort("ts", 1):
    print(f"  {a.get('gateId')!s:15} {a['kind']:9} {a['label'][:28]:28} #{a['attempt']} {a['status']:8} "
          f"{str(a.get('output') or a.get('commitSha') or '')[:110]}")
