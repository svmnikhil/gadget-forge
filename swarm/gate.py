"""One model session at a time, across everything this process starts.

The viewer's idea conversations (forge/runner.py) and the swarm's turns both pass
through this gate. A person's forging has priority: a swarm turn that is already running finishes, but no
new swarm turn starts while a person's message is waiting or running.

The gate covers sessions started by this process. Claude in the desktop app is its own session and is not
counted.
"""
import threading
from contextlib import contextmanager


class SessionGate:
    def __init__(self):
        self._cv = threading.Condition()
        self._holder = None            # ("person" | "swarm", label)
        self._people = 0               # people's turns waiting for the gate

    def holder(self):
        """("person" | "swarm", label) of the session running now, or None."""
        with self._cv:
            return self._holder

    @contextmanager
    def person(self, label):
        """A person's turn: waits for whatever is running, and holds off new swarm turns while it waits."""
        with self._cv:
            self._people += 1
            try:
                while self._holder is not None:
                    self._cv.wait()
                self._holder = ("person", label)
            finally:
                self._people -= 1
        try:
            yield
        finally:
            self.release()

    def try_swarm(self, label):
        """A swarm turn never waits: it starts only when nothing is running and no person is waiting."""
        with self._cv:
            if self._holder is not None or self._people:
                return False
            self._holder = ("swarm", label)
            return True

    def release(self):
        with self._cv:
            self._holder = None
            self._cv.notify_all()

    def state(self):
        with self._cv:
            return {"running": list(self._holder) if self._holder else None, "peopleWaiting": self._people}


GATE = SessionGate()
