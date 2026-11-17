"""Experience memory: what failed and what was learned, kept per user and gate.
Lessons are fed back into the brief for the next attempt and for later jobs."""
from datetime import timedelta

from .ledger import now


def write_learning(db, user, slug, gate_id, text, ttl_days=30, kind="failure"):
    db.learnings.insert_one({"userId": user, "ideaSlug": slug, "gate": gate_id, "text": text, "kind": kind,
                             "ts": now(), "ttlAt": now() + timedelta(days=ttl_days)})
