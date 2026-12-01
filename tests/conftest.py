

import os
os.environ.setdefault("GF_FW_OFF", "1")   # dedicated firmware tests unset this
os.environ.setdefault("GF_CAD_OFF", "1")  # tests that model in Solidcraft unset this

import pytest  # noqa: E402

CHOICES = {"decisions": [
    {"id": "place", "owner": "Steve", "question": "Where will it live?", "options": [
        {"id": "desk", "name": "On a desk", "line": "Sits in front of you, seen from the front.", "extra_cost_cad": 0, "recommended": True,
         "sets": {"place": "desk", "seen_from": "above"}},
        {"id": "shelf", "name": "On a shelf", "line": "Sits above eye level, seen from below.", "extra_cost_cad": 0,
         "sets": {"place": "shelf", "seen_from": "front"}}]},
    {"id": "power", "owner": "Tesla", "question": "How is it powered?", "options": [
        {"id": "usb", "name": "USB cable", "line": "Always plugged in; nothing to replace.", "extra_cost_cad": 0, "recommended": True,
         "sets": {"power": "usb"}},
        {"id": "cells", "name": "AA batteries", "line": "No cable; change the cells when they run down.", "extra_cost_cad": 4.5, "size": "larger",
         "sets": {"power": "battery"}}]}]}


@pytest.fixture(autouse=True)
def _choices_already_made(request, monkeypatch):
    """Most tests are about a later gate: for them a new idea arrives with its design choices offered and picked.
    A test marked `choices` starts at the choices gate itself."""
    if request.node.get_closest_marker("choices"):
        return
    from forge import session
    real = session.start

    def start(db, idea, user="demo", slug=None, **kw):
        r = real(db, idea, user, slug, **kw)
        if r["gates"] and r["gates"][0] == "design_choices" and "carried_on" not in r:      # a design carried on keeps its picks
            assert session.submit(db, r["jobId"], "design_choices", CHOICES)["passed"]
            power = "cells" if request.node.get_closest_marker("battery") else "usb"
            assert session.choose(db, r["jobId"], {"place": "desk", "power": power})["chosen"]
            db.messages.delete_many({"slug": r["slug"], "source": "system", "status": "queued"})   # the wake-up, not part of these tests
        return r
    monkeypatch.setattr(session, "start", start)


@pytest.fixture(autouse=True)
def _stand_in_bodies_are_not_judged_as_walls(request, monkeypatch):
    """The stand-in body most tests hand in is an open tray: no wall type at all. Tests marked `walls` judge real ones."""
    if not request.node.get_closest_marker("walls"):
        from forge import gates_body
        monkeypatch.setattr(gates_body, "wall_problem", lambda wall, shows: None)


@pytest.fixture(autouse=True)
def _the_real_databases_rules(monkeypatch):
    """The test database (mongomock) does not enforce the real database's validators. The Carry on button once
    wrote an action kind the real database refuses, and every test passed. Hold writes to the same rules here."""
    import mongomock
    from forge import migrations
    kinds = migrations.ACTIONS_V2["$jsonSchema"]["properties"]["kind"]["enum"]
    a_status = migrations.ACTIONS_V2["$jsonSchema"]["properties"]["status"]["enum"]

    def check(name, doc):
        if name == "actions":
            assert doc.get("kind") in kinds, f"the real database refuses an action of kind {doc.get('kind')!r}"
            assert doc.get("status") in a_status, f"the real database refuses an action with status {doc.get('status')!r}"
        if name == "jobs" and "status" in doc:
            assert doc["status"] in migrations.JOB_STATUSES, f"the real database refuses a job with status {doc['status']!r}"

    real_one, real_many = mongomock.collection.Collection.insert_one, mongomock.collection.Collection.insert_many
    real_u1, real_um = mongomock.collection.Collection.update_one, mongomock.collection.Collection.update_many

    def insert_one(self, doc, *a, **k):
        check(self.name, doc)
        return real_one(self, doc, *a, **k)

    def insert_many(self, docs, *a, **k):
        docs = list(docs)
        for d in docs:
            check(self.name, d)
        return real_many(self, docs, *a, **k)

    def setting(update):
        return (update or {}).get("$set") or {} if isinstance(update, dict) else {}

    def update_one(self, f, update, *a, **k):
        s = setting(update)
        if self.name == "jobs" and "status" in s:
            check("jobs", s)
        return real_u1(self, f, update, *a, **k)

    def update_many(self, f, update, *a, **k):
        s = setting(update)
        if self.name == "jobs" and "status" in s:
            check("jobs", s)
        return real_um(self, f, update, *a, **k)
    monkeypatch.setattr(mongomock.collection.Collection, "insert_one", insert_one)
    monkeypatch.setattr(mongomock.collection.Collection, "insert_many", insert_many)
    monkeypatch.setattr(mongomock.collection.Collection, "update_one", update_one)
    monkeypatch.setattr(mongomock.collection.Collection, "update_many", update_many)
