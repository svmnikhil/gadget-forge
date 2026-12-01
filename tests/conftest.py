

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
