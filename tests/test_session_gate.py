"""One model session at a time: a person's turn goes first, a swarm turn never waits."""
import threading

from swarm.gate import SessionGate


def test_a_swarm_turn_starts_only_when_nothing_runs():
    g = SessionGate()
    assert g.try_swarm("epoch 1 run") and g.state()["running"] == ["swarm", "epoch 1 run"]
    assert not g.try_swarm("another")                       # one at a time
    g.release()
    assert g.try_swarm("another")


def test_a_waiting_person_holds_off_new_swarm_turns_and_then_goes_first():
    g = SessionGate()
    assert g.try_swarm("fix")
    entered = threading.Event()

    def person():
        with g.person("desk lamp"):
            entered.set()

    t = threading.Thread(target=person)
    t.start()
    while not g.state()["peopleWaiting"]:
        pass
    assert not entered.is_set() and not g.try_swarm("judge")   # the running turn finishes; no new one starts
    g.release()
    t.join(2)
    assert entered.is_set() and g.state()["running"] is None
