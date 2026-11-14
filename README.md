# gadgetforge-runner

Headless runner for Gadget Forge. MongoDB "Agents in Context Toronto", track 3: Finish the Job.

A Forge click becomes a job. The job is split into gates before any runner touches it. A LangGraph
runner leases the job, has role agents do the work, and lets code decide whether each gate passed.
MongoDB Atlas holds the queue, the ledger, the checkpoints and the experience memory.

| Track-3 question | Answer | Where |
|---|---|---|
| Took effect vs only sent | Rows go `pending -> sent -> verified`. Only a passing gate (code) flips `sent` to `verified`. | `forge/ledger.py`, `forge/gates.py` |
| Resume without replay | Checkpoint after every node; expired lease lets another runner continue the same thread. | `runner/main.py`, `runner/graph.py` |
| Systems change underneath | Each gate names `dependsOn`; a gate is skipped only if its system hashes still match. | `forge/hashes.py`, `ledger.gate_cache_hit` |
| Past experience | Gate failures are embedded into `learnings`; recalled by vector search + rerank on retry. | `forge/learnings.py` |
| Stop mid-run | `POST /jobs/{id}/cancel`; checked before every gate. | `api/app.py` |

## Run (one command, one URL)
```
python -m gadgetforge      # API + supervised runner; opens http://localhost:8000
```
The page has Forge, Cancel, Merge, and a **Kill runner** button that sends a real SIGKILL to the
runner process; **Restart runner** starts a new one, which resumes the job from its Atlas checkpoint.

## Run the pieces separately
```
pip install -r requirements.txt
cp .env.example .env
# edit .env (it is loaded automatically; no `source` needed)
python -m scripts.setup_atlas          # collections, validators, indexes
uvicorn api.app:app --port 8000        # UI + API
python -m runner.main                  # the runner; kill and restart it freely
python -m pytest -q tests              # full flow on in-memory Mongo with fake role agents
```

## Status
- Tested (in-memory Mongo, fake roles): planning, lease, ledger, Physics and Electrical gates, retry
  with a learning, crash and resume by a second runner, re-verify after a KiCad change, cancel, merge.
- Not yet run against real services: Atlas (validators, change streams, vector index),
  the Atlas Embedding/Reranking API calls, the model-backed Physics role, and the Electrical role
  over the KiCad MCP server (tool names in `method/gates.yaml` must be checked against the server).
- `api/static/index.html` is a debug page; replace it with the Gadget Forge UI artifact.
- `roles/*.md` and `method/method.md` are placeholders for the existing files.
