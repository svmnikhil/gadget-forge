"""Headless runner loop. `python -m runner.main`. Kill it at any time; restart resumes."""
import os
import socket
import time
from datetime import timedelta

from langgraph.checkpoint.mongodb import MongoDBSaver
from langgraph.types import Command
from pymongo import MongoClient

import forge
from forge import ledger
from runner.graph import build_graph
from runner.roles import ROLES, reflect


def thread(job, runner_id):
    # runner_id travels in config, not in checkpointed state: a different runner may resume the job
    return {"configurable": {"thread_id": f"{job['_id']}:{job.get('run', 0)}", "runner_id": runner_id},
            "run_name": f"job {job['ideaSlug']} {job['_id']}", "tags": ["gadgetforge", job["ideaSlug"]],
            "metadata": {"jobId": str(job["_id"]), "run": job.get("run", 0)}}


def step(db, graph, runner_id):
    """One scheduling decision. Returns True if it did any work."""
    job = db.jobs.find_one_and_update({"status": "merge_approved"}, {"$set": {"status": "merging"}})
    if job:
        graph.invoke(Command(resume=True), thread(job, runner_id))
        return True
    job = ledger.lease(db, runner_id)
    if not job:
        return False
    cfg = thread(job, runner_id)
    if graph.get_state(cfg).next:      # a checkpoint exists mid-run: continue, don't replay
        print(f"[resume] job {job['_id']} from checkpoint at: {', '.join(graph.get_state(cfg).next)}", flush=True)
        graph.invoke(None, cfg)
    else:
        graph.invoke({"job_id": str(job["_id"])}, cfg)
    return True


def main():
    forge.require_config()
    client = MongoClient(os.environ["MONGODB_URI"])
    db = client[os.environ.get("MONGODB_DB", "forge")]
    graph = build_graph(db, ROLES, MongoDBSaver(client, db_name=db.name, ttl=forge.CHECKPOINT_TTL_S), reflect=reflect)
    runner_id = f"{socket.gethostname()}-{os.getpid()}"
    # A previous runner on this machine is dead if we are starting: release its leases now
    # instead of waiting for them to time out. (Other machines' leases still expire normally.)
    freed = db.jobs.update_many({"status": "running", "runnerId": {"$regex": f"^{socket.gethostname()}-"}},
                                {"$set": {"leaseUntil": ledger.now() - timedelta(seconds=1)}}).modified_count
    if freed:
        print(f"resuming {freed} job(s) left running by a previous runner on this machine")
    print("runner", runner_id, "waiting for jobs")
    while True:
        if not step(db, graph, runner_id):
            time.sleep(1)


if __name__ == "__main__":
    main()
