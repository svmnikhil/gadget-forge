"""The headless runner as a LangGraph StateGraph.
pick_job -> load_context -> role_agent -> run_gate -> commit -> (loop) ... -> await_merge
A checkpoint is written after every node; thread_id = "<jobId>:<run>"."""
import time
import uuid
from typing import Optional, TypedDict

from bson import ObjectId
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from forge import gates as gate_checks
from forge import gitops, hashes, learnings, ledger

MAX_ATTEMPTS = 4
ATTEMPT_LIMIT_S = 300       # one gate attempt may run this long, then it fails and is retried


class State(TypedDict, total=False):
    job_id: str
    gate_idx: int
    attempt: int
    recall: list
    sys_hashes: dict
    drc: Optional[dict]
    role_error: Optional[str]
    exec_id: str
    route: str          # work | merge | halt
    halt_reason: str


def build_graph(db, roles, checkpointer, reflect=None):
    """roles: {"Physics": fn, "Electrical": fn}; fn(ctx) does the work through ctx.record()."""

    def job_of(state):
        return db.jobs.find_one({"_id": ObjectId(state["job_id"])})

    def pick_job(state):
        job = job_of(state)
        sha = gitops.ensure_branch(job["branch"], job["createdBy"], job["ideaSlug"], job["prompt"])
        if not db.actions.find_one({"jobId": job["_id"], "label": "c0"}):
            db.actions.insert_one({"jobId": job["_id"], "gateId": None, "kind": "commit", "label": "c0",
                                   "status": "verified", "commitSha": sha, "attempt": 1,
                                   "planned": False, "ts": ledger.now()})
        return {"gate_idx": 0}

    def load_context(state, config):
        job = job_of(state)
        jid, idx = job["_id"], state["gate_idx"]
        ddir = gitops.design_dir(job["createdBy"], job["ideaSlug"])
        while True:
            if ledger.cancelled(db, jid):
                return {"route": "halt", "halt_reason": "cancelled"}
            if not ledger.renew(db, jid, config["configurable"]["runner_id"]):
                return {"route": "halt", "halt_reason": "lease lost"}
            if idx >= len(job["gates"]):
                return {"gate_idx": idx, "route": "finish"}
            gate = job["gates"][idx]
            if gate["check"] == "human":
                return {"gate_idx": idx, "route": "merge"}
            sysh = hashes.system_hashes(gate["dependsOn"], ddir)
            if ledger.gate_cache_hit(db, jid, gate["gateId"], sysh):
                idx += 1          # already verified against the same systems: skip, don't replay
                continue
            attempt = 1 + db.actions.count_documents(
                {"jobId": jid, "gateId": gate["gateId"], "kind": "gate",
                 "status": {"$in": ["verified", "failed"]}})
            if attempt > MAX_ATTEMPTS:
                ledger.set_job(db, jid, status="failed")
                return {"route": "halt", "halt_reason": f"{gate['gateId']} failed {MAX_ATTEMPTS}x"}
            ledger.set_gate_status(db, jid, gate["gateId"], "running")
            recalled = learnings.recall(db, job["createdBy"], gate["gateId"],
                                        f"{gate['gateId']}: {job['prompt']}")
            # Self-learning: lessons written after earlier failures of this gate (this job first,
            # then other jobs), plus the raw failure from the ledger.
            lessons = ledger.recent_lessons(db, job["createdBy"], gate["gateId"])
            recalled = [f"LESSON from an earlier failed attempt: {t}" for t in lessons] + recalled
            last_fail = db.actions.find_one({"jobId": jid, "gateId": gate["gateId"], "kind": "gate",
                                             "passed": False}, sort=[("ts", -1)])
            if last_fail and last_fail.get("output"):
                recalled = [f"Your previous attempt at this gate FAILED the check: {last_fail['output']}"] + recalled
            if recalled:
                print(f"[learn] {gate['gateId']} attempt {attempt} starts with {len(recalled)} recalled note(s)", flush=True)
            return {"gate_idx": idx, "attempt": attempt, "recall": recalled, "sys_hashes": sysh,
                    "route": "work", "drc": None}

    def role_agent(state, config):
        job = job_of(state)
        gate = job["gates"][state["gate_idx"]]

        exec_id = uuid.uuid4().hex[:8]      # new on every (re)execution, including after a crash
        ledger.begin_execution(db, job["_id"], gate["gateId"], exec_id)

        def record(kind, label, **extra):   # every write / tool call: ledger row + lease renewal
            ledger.record_sent(db, job["_id"], gate["gateId"], kind, label, state["attempt"],
                               exec_id, **extra)
            ledger.renew(db, job["_id"], config["configurable"]["runner_id"])

        print(f"[role] {gate['role']} working on {gate['gateId']} (attempt {state['attempt']})", flush=True)
        idea_file = gitops.design_dir(job["createdBy"], job["ideaSlug"]) / "idea.md"
        ctx = {"prompt": idea_file.read_text().strip() if idea_file.exists() else job["prompt"], "gate": gate, "attempt": state["attempt"],
               "recall": state.get("recall", []), "record": record,
               "bench": db.settings.find_one({"_id": job["createdBy"]}) or {},
               "renew": lambda: ledger.renew(db, job["_id"], config["configurable"]["runner_id"]),
               "deadline": time.time() + ATTEMPT_LIMIT_S,
               "design_dir": gitops.design_dir(job["createdBy"], job["ideaSlug"])}
        try:
            return {"drc": roles[gate["role"]](ctx), "role_error": None, "exec_id": exec_id}
        except Exception as e:      # the gate will record the failure; the runner stays alive
            root = e
            while getattr(root, "exceptions", None):
                root = root.exceptions[0]
            return {"drc": None, "exec_id": exec_id,
                    "role_error": f"{gate['role']} role crashed: {type(root).__name__}: {root}"[:600]}

    def run_gate(state):
        job = job_of(state)
        gate = job["gates"][state["gate_idx"]]
        ddir = gitops.design_dir(job["createdBy"], job["ideaSlug"])
        if state.get("role_error"):
            passed, output, paths = False, state["role_error"], []
        elif gate["check"] == "gate_physics":
            passed, output, paths = gate_checks.gate_physics(ddir)
        elif gate["check"] == "gate_electrical_bench":
            passed, output, paths = gate_checks.gate_electrical_bench(ddir)
        elif gate["check"] == "gate_mechanical":
            passed, output, paths = gate_checks.gate_mechanical(ddir)
        else:
            passed, output, paths = gate_checks.gate_electrical(ddir, state.get("drc"))
        print(f"[gate] {gate['gateId']} attempt {state['attempt']}: "
              f"{'VERIFIED' if passed else 'FAILED'} - {output[:200]}", flush=True)
        ledger.record_gate(db, job["_id"], gate["gateId"], gate["check"], state["attempt"], passed,
                           hashes.input_hash(paths), state["sys_hashes"], output,
                           state.get("exec_id"))
        if not passed:
            learnings.write_learning(db, job["createdBy"], job["ideaSlug"], gate["gateId"], output)
            if reflect:      # observability: turn the failure and its trace into a lesson for the retry
                trace = [f"{a['kind']} {a['label']}: {str(a.get('args') or '')[:160]} -> {str(a.get('result') or '')[:200]}"
                         for a in db.actions.find({"jobId": job["_id"], "gateId": gate["gateId"],
                                                   "execId": state.get("exec_id")}).sort("ts", 1)][-25:]
                try:
                    lesson = reflect(gate["gateId"], job["prompt"], output, trace)
                except Exception as e:
                    lesson = None
                    print(f"[learn] reflection failed: {e}", flush=True)
                if lesson:
                    learnings.write_learning(db, job["createdBy"], job["ideaSlug"], gate["gateId"], lesson,
                                             kind="lesson")
                    db.actions.insert_one({"jobId": job["_id"], "gateId": gate["gateId"], "kind": "plan",
                                           "label": "lesson learned", "status": "verified", "attempt": state["attempt"],
                                           "planned": False, "ts": ledger.now(), "result": lesson})
                    print(f"[learn] lesson: {lesson[:220]}", flush=True)
        return {"route": "commit" if passed else "retry"}

    def commit(state):
        job = job_of(state)
        gate = job["gates"][state["gate_idx"]]
        sha = gitops.commit(f"{job['ideaSlug']}: {gate['gateId']} verified")
        ledger.record_commit(db, job["_id"], gate["gateId"], sha)
        return {"gate_idx": state["gate_idx"] + 1}

    def _land_on_main(job, note):
        sha = gitops.merge_to_main(job["branch"])
        db.actions.insert_one({"jobId": job["_id"], "gateId": None, "kind": "commit", "label": note,
                               "status": "verified", "commitSha": sha, "attempt": 1, "planned": False,
                               "ts": ledger.now()})
        first = db.jobs.find_one({"createdBy": job["createdBy"], "ideaSlug": job["ideaSlug"]},
                                 sort=[("createdAt", 1)])
        db.ideas.update_one({"userId": job["createdBy"], "slug": job["ideaSlug"]},
                            {"$set": {"mainSha": sha, "status": "verified", "summary": first["prompt"]}},
                            upsert=True)
        ledger.set_job(db, job["_id"], status="done")
        print(f"[main] {job['ideaSlug']} is on main at {sha[:10]} ({note})", flush=True)

    def await_merge(state):
        job = job_of(state)
        ledger.set_job(db, job["_id"], status="awaiting_merge")
        interrupt({"jobId": state["job_id"]})          # resumes when the UI approves the merge
        ledger.record_gate(db, job["_id"], "merge_review", "human", 1, True, "approved", {}, "merged by user")
        _land_on_main(job, "merged into the idea on main")
        return {"route": "halt", "halt_reason": "done"}

    def finish(state):                                  # a new idea: all gates passed, no review needed
        _land_on_main(job_of(state), "new idea created on main")
        return {"route": "halt", "halt_reason": "done"}

    g = StateGraph(State)
    for name, fn in [("pick_job", pick_job), ("load_context", load_context), ("role_agent", role_agent),
                     ("run_gate", run_gate), ("commit", commit), ("await_merge", await_merge),
                     ("finish", finish)]:
        g.add_node(name, fn)
    g.add_edge(START, "pick_job")
    g.add_edge("pick_job", "load_context")
    g.add_conditional_edges("load_context", lambda s: s["route"],
                            {"work": "role_agent", "merge": "await_merge", "finish": "finish", "halt": END})
    g.add_edge("role_agent", "run_gate")
    g.add_conditional_edges("run_gate", lambda s: s["route"],
                            {"commit": "commit", "retry": "load_context"})
    g.add_edge("commit", "load_context")
    g.add_edge("await_merge", END)
    g.add_edge("finish", END)
    return g.compile(checkpointer=checkpointer)
