"""Experience memory: gate failures embedded into `learnings`, recalled with $vectorSearch
(pre-filtered by user) and reranked. Uses the Atlas Embedding and Reranking API.
NOTE: request shapes follow the Voyage-style API at ai.mongodb.com/v1; confirm against the
API reference on first run. Any failure here degrades to "no recall", never blocks a job."""
import os
from datetime import timedelta

import requests

from .ledger import now

BASE = "https://ai.mongodb.com/v1"
INDEX = "learnings_vector"


def _post(path, body):
    r = requests.post(f"{BASE}/{path}", json=body, timeout=20,
                      headers={"Authorization": f"Bearer {os.environ['ATLAS_AI_API_KEY']}"})
    r.raise_for_status()
    return r.json()


def embed(text, input_type):
    out = _post("embeddings", {"input": [text], "input_type": input_type,
                               "model": os.environ.get("EMBED_MODEL", "voyage-4")})
    return out["data"][0]["embedding"]


def write_learning(db, user, slug, gate_id, text, ttl_days=30, kind="failure"):
    doc = {"userId": user, "ideaSlug": slug, "gate": gate_id, "text": text, "kind": kind, "ts": now(),
           "ttlAt": now() + timedelta(days=ttl_days)}
    try:
        doc["embedding"] = embed(text, "document")
    except Exception as e:  # still keep the lesson; it just won't be vector-searchable
        doc["embedError"] = str(e)
    db.learnings.insert_one(doc)


def recall(db, user, gate_id, query, k=3):
    try:
        hits = list(db.learnings.aggregate([
            {"$vectorSearch": {"index": INDEX, "path": "embedding", "queryVector": embed(query, "query"),
                               "numCandidates": 100, "limit": 10,
                               "filter": {"userId": user}}},
            {"$project": {"text": 1, "gate": 1, "ideaSlug": 1, "_id": 0}}]))
        if len(hits) > k:
            rr = _post("rerank", {"query": query, "documents": [h["text"] for h in hits],
                                  "model": os.environ.get("RERANK_MODEL", "rerank-2.5"), "top_k": k})
            hits = [hits[x["index"]] for x in rr["data"]]
        return [h["text"] for h in hits[:k]]
    except Exception:
        return []
