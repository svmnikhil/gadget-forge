"""Run several ideas end to end (Atlas + model + KiCad, no UI) and write a report.
`python -m scripts.batch` or `python -m scripts.batch "idea one" "idea two"`"""
import json
import os
import sys
import time

from langgraph.checkpoint.mongodb import MongoDBSaver
from pymongo import MongoClient

import forge
from forge import gitops, ledger
from runner.graph import build_graph
from runner.main import step
from runner.roles import ROLES, reflect

DEFAULT = [
    "A simple flashlight with a toggle button to click ON/OFF. 500 lumens.",
    "Build me a nightlight that plugs into the wall and turns on when the room is dark.",
    "A USB-powered desk lamp with an on/off switch.",
    "A battery-powered bike tail light with a latching button.",
    "A dimmable LED lamp with a knob, powered from a USB wall adapter.",
    "A battery-powered emergency light with a fuse and a toggle switch.",
]

forge.require_config()
client = MongoClient(os.environ["MONGODB_URI"])
db = client[os.environ.get("MONGODB_DB", "forge")]
graph = build_graph(db, ROLES, MongoDBSaver(client, db_name=db.name, ttl=forge.CHECKPOINT_TTL_S), reflect=reflect)
report = []
for n, prompt in enumerate(sys.argv[1:] or DEFAULT, 1):
    slug = f"batch-{int(time.time())}-{n}"
    job_id = ledger.create_job(db, slug, prompt, "batch", evolve=False)
    t0 = time.time()
    try:
        while db.jobs.find_one({"_id": job_id})["status"] in ("queued", "running"):
            if not step(db, graph, "batch"):
                break
    except Exception as e:
        print("RUNNER ERROR", type(e).__name__, e, flush=True)
    job = db.jobs.find_one({"_id": job_id})
    A = list(db.actions.find({"jobId": job_id}).sort("ts", 1))
    d = gitops.design_dir("batch", slug)
    read = lambda rel: (d / rel).read_text() if (d / rel).exists() else None
    entry = {"prompt": prompt, "slug": slug, "status": job["status"], "seconds": round(time.time() - t0),
             "gates": {g["gateId"]: g["status"] for g in job["gates"]},
             "attempts": [{"gate": a["gateId"], "try": a["attempt"], "passed": a.get("passed"), "output": a.get("output")}
                          for a in A if a["kind"] == "gate"],
             "lessons": [a.get("result") for a in A if a["label"] == "lesson learned"],
             "wires": [a.get("result") for a in A if a["label"] == "draw wires"],
             "tools": [a["label"] for a in A if a["kind"] == "tool_call" and a["gateId"] == "electrical_drc"],
             "netlist": read("phase-5/netlist.txt"), "bom": read("phase-5/bom.json"),
             "enclosure": read("phase-6/enclosure.json"), "assumptions": read("phase-3/assumptions.md"),
             "dir": str(d)}
    report.append(entry)
    print(f"=== {n}. {prompt}\n    {entry['status']} in {entry['seconds']}s {entry['gates']}", flush=True)
    os.makedirs(".loop", exist_ok=True)
    with open(".loop/batch-report.json", "w") as f:
        json.dump(report, f, indent=1, default=str)
print("report: .loop/batch-report.json")
