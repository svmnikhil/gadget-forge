"""Slice 2: the work queue. Leases, the fixed release reasons, and every illegal status change refused."""
from datetime import timedelta

import mongomock
import pytest

from swarm import queue
from swarm.queue import QueueError

ACC = {"test": "tests/acceptance/test_w.py", "environment": "unit", "expected": "passes",
       "source": "def test_w():\n    assert True\n"}


@pytest.fixture
def db():
    return mongomock.MongoClient().forge


def make(db, **kw):
    return queue.create(db, **{"title": "a change", "element": "platform", "files": ["forge/x.py"],
                               "acceptance": dict(ACC), **kw})


def at_status(db, status):
    """An item walked to `status` along legal transitions."""
    paths = {"queued": [], "designed": ["designed"], "examined": ["designed", "examined"],
             "preflight": ["designed", "examined", "preflight"],
             "building": ["designed", "examined", "preflight", "building"],
             "checking": ["designed", "examined", "preflight", "building", "checking"],
             "awaiting_director": ["designed", "examined", "preflight", "building", "checking", "awaiting_director"],
             "applied": ["designed", "examined", "preflight", "building", "checking", "applied"],
             "observed": ["designed", "examined", "preflight", "building", "checking", "applied", "observed"],
             "done": ["designed", "examined", "preflight", "building", "checking", "applied", "observed", "done"],
             "reverted": ["designed", "examined", "preflight", "building", "checking", "applied", "reverted"],
             "released": ["released"]}
    item = make(db)
    if status == "blocked":
        return queue.block(db, item["_id"], "director", "needs a person")
    for s in paths[status]:
        queue.transition(db, item["_id"], s)
    return db.work_items.find_one({"_id": item["_id"]})


def test_create_refuses_an_item_without_a_test_or_files(db):
    with pytest.raises(QueueError):
        make(db, acceptance={"test": "", "environment": "unit", "source": ""})
    with pytest.raises(QueueError):
        make(db, files=[])
    with pytest.raises(QueueError):
        make(db, element="marketing")
    with pytest.raises(QueueError):
        make(db, acceptance={**ACC, "environment": "moon"})


@pytest.mark.parametrize("frm", queue.STATUSES)
def test_every_illegal_transition_is_refused_and_every_legal_one_works(db, frm):
    for to in queue.STATUSES:
        item = at_status(db, frm)
        if to in queue.TRANSITIONS[frm]:
            assert queue.transition(db, item["_id"], to)["status"] == to
        else:
            with pytest.raises(QueueError):
                queue.transition(db, item["_id"], to)
            assert db.work_items.find_one({"_id": item["_id"]})["status"] == frm
    with pytest.raises(QueueError):
        queue.transition(db, at_status(db, frm)["_id"], "finished")


def test_examined_freezes_the_test_and_a_later_edit_is_detected(db):
    item = at_status(db, "designed")
    item = queue.mark_examined(db, item["_id"], "examiner")
    assert item["status"] == "examined" and item["acceptance"]["hash"] and queue.acceptance_intact(item)
    item["acceptance"]["source"] += "# weakened\n"
    assert not queue.acceptance_intact(item)


def test_lease_one_holder_renewal_and_hard_cap(db):
    t0 = queue.now()
    item = at_status(db, "examined")
    queue.take(db, item["_id"], "turn-1", "preflight", at=t0)
    with pytest.raises(QueueError):
        queue.take(db, item["_id"], "turn-2", "preflight", at=t0)
    with pytest.raises(QueueError):
        queue.renew(db, item["_id"], "turn-2", at=t0)
    queue.renew(db, item["_id"], "turn-1", at=t0 + timedelta(minutes=5))
    with pytest.raises(QueueError):
        queue.renew(db, item["_id"], "turn-1", at=t0 + queue.HARD_CAP)


def test_a_renewed_lease_does_not_lapse_but_the_cap_always_does(db):
    t0 = queue.now()
    item = at_status(db, "examined")
    queue.take(db, item["_id"], "turn-1", "preflight", at=t0)
    for m in (5, 10, 15, 20, 25, 30, 35, 40):
        queue.renew(db, item["_id"], "turn-1", at=t0 + timedelta(minutes=m))
    assert queue.reap(db, at=t0 + timedelta(minutes=44)) == []
    assert queue.reap(db, at=t0 + timedelta(minutes=45)) == [(item["_id"], "returned")]


def test_a_lapsed_lease_returns_the_item_and_a_second_stall_blocks_it(db):
    t0 = queue.now()
    item = at_status(db, "examined")
    queue.take(db, item["_id"], "turn-1", "preflight", at=t0)
    queue.transition(db, item["_id"], "building", at=t0)
    assert queue.reap(db, at=t0 + timedelta(minutes=14)) == []
    assert queue.reap(db, at=t0 + timedelta(minutes=15)) == [(item["_id"], "returned")]
    back = db.work_items.find_one({"_id": item["_id"]})
    assert back["status"] == "examined" and back["lease"] is None and back["stalls"] == 1
    assert back["acceptance"]["source"] == ACC["source"]
    t1 = t0 + timedelta(hours=1)
    queue.take(db, item["_id"], "turn-2", "preflight", at=t1)
    assert queue.reap(db, at=t1 + timedelta(minutes=16)) == [(item["_id"], "blocked")]
    blocked = db.work_items.find_one({"_id": item["_id"]})
    assert blocked["status"] == "blocked" and blocked["blockedOn"] == "director" and blocked["lease"] is None
    assert queue.unblock(db, item["_id"], "director", "read the log, try again")["status"] == "examined"


def test_release_needs_a_fixed_reason_and_a_note(db):
    item = at_status(db, "building")
    with pytest.raises(QueueError):
        queue.release(db, item["_id"], "too_hard", "gave up")
    with pytest.raises(QueueError):
        queue.release(db, item["_id"], "missing_dependency", "  ")
    out, kids = queue.release(db, item["_id"], "missing_dependency", "needs the secrets store first")
    assert out["status"] == "released" and out["release"]["reason"] == "missing_dependency" and kids == []
    assert out["lease"] is None


def test_approach_dead_must_write_a_graveyard_record(db):
    item = at_status(db, "building")
    with pytest.raises(QueueError):
        queue.release(db, item["_id"], "approach_dead", "it cannot work")
    with pytest.raises(QueueError):
        queue.release(db, item["_id"], "approach_dead", "it cannot work", graveyard={"approach": "mesh from image"})
    assert db.graveyard.count_documents({}) == 0
    queue.release(db, item["_id"], "approach_dead", "it cannot work", graveyard={
        "approach": "mesh from image", "whyItFailed": "walls not printable", "evidence": "logs/w1.txt"})
    grave = queue.graveyard_for(db, "platform")
    assert len(grave) == 1 and grave[0]["appliesTo"] == [item["_id"]] and grave[0]["whyItFailed"]


def test_needs_split_must_carry_two_to_four_children(db):
    child = {"title": "half", "element": "platform", "files": ["forge/x.py"], "acceptance": dict(ACC)}
    for n in (0, 1, 5):
        item = at_status(db, "building")
        with pytest.raises(QueueError):
            queue.release(db, item["_id"], "needs_split", "too big", children=[dict(child)] * n)
    item = at_status(db, "building")
    before = db.work_items.count_documents({})
    out, kids = queue.release(db, item["_id"], "needs_split", "too big", children=[dict(child), dict(child)])
    assert len(kids) == 2 and db.work_items.count_documents({}) == before + 2
    for k in kids:
        c = db.work_items.find_one({"_id": k})
        assert c["parent"] == item["_id"] and c["source"] == "split" and c["status"] == "queued"


def test_a_fault_or_an_unavailable_environment_never_counts_as_an_attempt(db):
    item = at_status(db, "building")
    queue.record_attempt(db, item["_id"], "first try", "claude-opus-5-5", "fault")
    queue.record_attempt(db, item["_id"], "first try", "claude-opus-5-5", "fail", unavailable=["acceptance:mac"])
    queue.record_attempt(db, item["_id"], "first try", "claude-opus-5-5", "pass")
    item = db.work_items.find_one({"_id": item["_id"]})
    assert len(item["attempts"]) == 3 and queue.failures(item) == 0
    item = queue.record_attempt(db, item["_id"], "second try", "claude-opus-5-5", "fail")
    assert queue.failures(item) == 1
    with pytest.raises(QueueError):
        queue.record_attempt(db, item["_id"], "x", "m", "maybe")


def test_next_ready_waits_for_dependencies_and_skips_leased_items(db):
    first = make(db)
    second = make(db, depends_on=[first["_id"]])
    assert [i["_id"] for i in queue.next_ready(db)] == [first["_id"]]
    for s in ("designed", "examined", "preflight", "building", "checking", "applied", "observed", "done"):
        queue.transition(db, first["_id"], s)
    assert [i["_id"] for i in queue.next_ready(db)] == [second["_id"]]


def test_the_migration_adds_the_swarm_collections_and_is_idempotent():
    from forge import migrations
    names = {"work_items", "epochs", "graveyard", "swarm_counters"}
    assert migrations.SCHEMA_VERSION >= 5 and names <= set(migrations.SWARM_VALIDATORS) | {"swarm_counters"}
    statuses = migrations.SWARM_VALIDATORS["work_items"]["$jsonSchema"]["properties"]["status"]["enum"]
    assert tuple(statuses) == queue.STATUSES
    calls = []

    class FakeColl:
        def create_index(self, *a, **k):
            calls.append(("index", k.get("name")))

    class FakeDb:
        made = []

        def list_collection_names(self):
            return list(self.made)

        def create_collection(self, name, validator=None):
            self.made.append(name)

        def command(self, *a, **k):
            calls.append(("collMod", a[1]))

        def __getattr__(self, name):
            return FakeColl()

    fake = FakeDb()
    migrations._v5_swarm_queue(fake)
    migrations._v5_swarm_queue(fake)
    assert set(fake.made) == names and len(fake.made) == 4


def test_a_design_or_examine_turn_leases_the_item_where_it_stands(db):
    t0 = queue.now()
    item = make(db)
    queue.take(db, item["_id"], "conductor-1", at=t0)
    with pytest.raises(QueueError):
        queue.take(db, item["_id"], "conductor-2", at=t0)
    assert queue.next_ready(db) == []
    assert queue.reap(db, at=t0 + timedelta(minutes=16)) == [(item["_id"], "returned")]
    back = db.work_items.find_one({"_id": item["_id"]})
    assert back["status"] == "queued" and back["lease"] is None and back["stalls"] == 1
    queue.take(db, item["_id"], "conductor-3", at=t0 + timedelta(hours=1))
    assert queue.reap(db, at=t0 + timedelta(hours=2)) == [(item["_id"], "blocked")]
    with pytest.raises(QueueError):
        queue.take(db, at_status(db, "applied")["_id"], "x")
