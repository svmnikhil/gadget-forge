"""Steve's acceptance review: the whole gadget against the goal spec, by a session that did not design it."""
import json

from bodyhelp import acceptance, body_submission
from forge import gitops, runner, session, skills
from test_flow import BENCH_FW, PHYSICS, SPEC, bench_submission, env, run_to_electrical  # noqa: F401


def _to_review(db):
    jid = session.start(db, "A desk light with a button", "nikhil")["jobId"]
    run_to_electrical(db, jid)
    assert session.submit(db, jid, "electrical_bench", bench_submission())["passed"]
    assert session.submit(db, jid, "firmware_bench", {"firmware": BENCH_FW, "rationale": "t"})["passed"]
    r = session.submit(db, jid, "body_bench", body_submission())
    assert r["passed"] and r["state"] == "review_pending" and r["next_gate"] == "acceptance"
    return jid


def test_the_designers_stop_and_a_fresh_session_reviews(env):
    db = env
    jid = _to_review(db)
    woke = [m["text"] for m in db.messages.find({"source": "system", "status": "queued"})]
    assert woke == [session.REVIEW_WAKE]                                                # the runner is woken for the review
    assert runner.reviewing(db, "nikhil", session.status(db, jid)["slug"])              # and starts it with no memory of the design
    assert session.brief(db, jid, reviewer=False)["state"] == "review_pending"          # the designing session is told to stop
    assert not session.submit(db, jid, "acceptance", acceptance(db, jid), reviewer=False)["accepted"]
    b = session.brief(db, jid)
    assert b["gate"] == "acceptance" and b["role"] == "Steve" and b["skills_given"]["skills"] == ["acceptance-review"]
    assert "You did not design this gadget" in b["task"] and len(b["must_judge"]) >= 4
    assert "phase-5/design.json" in b["the_design"]["files"] and b["the_design"]["wiring_checks"]["checks"]
    assert "rationale" not in json.dumps(b["the_design"]["body"])                       # the designers' own case for it is not shown
    cfg = json.loads(runner.mcp_config("r1", "nikhil", review=True).read_text())
    assert cfg["mcpServers"]["gadgetforge"]["env"]["GF_REVIEW"] == "1"
    assert "GF_REVIEW" not in json.loads(runner.mcp_config("r2", "nikhil").read_text())["mcpServers"]["gadgetforge"]["env"]


def test_a_review_must_judge_every_line_from_a_real_file(env):
    db = env
    jid = _to_review(db)
    full = acceptance(db, jid)
    r = session.submit(db, jid, "acceptance", {**full, "checked": full["checked"][1:]})
    assert not r["passed"] and "not judged" in r["output"] and r["state"] == "design"   # the reviewer's own fault: same gate again
    made_up = {**full, "checked": [{**c, "evidence": "phase-9/nothing.json"} for c in full["checked"]]}
    assert "is not a file of this design" in session.submit(db, jid, "acceptance", made_up)["output"]
    unmet = {**full, "checked": [{**full["checked"][0], "met": "no"}] + full["checked"][1:]}
    assert "no blocking finding says which gate" in session.submit(db, jid, "acceptance", unmet)["output"]
    r = session.submit(db, jid, "acceptance", full)
    assert r["passed"] and r["state"] == "done" and r["output"].startswith("accepted")


def test_a_blocking_finding_sends_the_design_back_to_the_gate_that_owns_it(env):
    db = env
    jid = _to_review(db)
    db.messages.delete_many({})
    fault = {"owner": "electrical_bench", "what": "The light is too dim to see across a desk.",
             "measured": "phase-5/checks.json: LED current 3 mA", "blocking": True}
    note = {"owner": "body_bench", "what": "The lid is plain.", "measured": "", "blocking": False}
    r = session.submit(db, jid, "acceptance", acceptance(db, jid, findings=[fault, note], verdict="send_back"))
    assert not r["passed"] and r["state"] == "sent_back" and r["reopened"] == ["electrical_bench", "firmware_bench", "body_bench"]
    assert [m["text"] for m in db.messages.find({"status": "queued"})] == [session.SENT_BACK_WAKE]
    job = session._job(db, jid)
    assert not runner.reviewing(db, "nikhil", job["ideaSlug"])                           # the designers are back at work
    b = session.brief(db, jid, reviewer=False)
    assert b["gate"] == "electrical_bench" and b["attempt"] == 2
    assert b["sent_back_by_the_review"]["findings"] == [{"what": fault["what"], "measured": fault["measured"]}]
    # fixed, then every later gate is done again, then reviewed again
    assert session.submit(db, jid, "electrical_bench", bench_submission("330"))["passed"]
    assert "sent_back_by_the_review" not in session.brief(db, jid)                      # firmware was not faulted
    assert session.submit(db, jid, "firmware_bench", {"firmware": BENCH_FW, "rationale": "t"})["passed"]
    assert session.submit(db, jid, "body_bench", body_submission())["state"] == "review_pending"
    r = session.submit(db, jid, "acceptance", acceptance(db, jid))
    assert r["passed"] and r["state"] == "done"
    d = gitops.design_dir(job["createdBy"], job["ideaSlug"])
    assert json.loads((d / "phase-7" / "acceptance.json").read_text())["verdict"] == "accept"


def test_stevens_review_skill_is_given_only_at_the_review():
    names = lambda at: [n for n, _ in skills.for_member("Steve", {"always"}, at)]
    assert names("acceptance") == ["acceptance-review"] and "acceptance-review" not in names("spec")


def test_the_review_note_waits_for_a_fresh_session_and_is_not_handed_to_the_designers(env):
    """The focus timer: the body passed while the designers' session was still at work; the note that wakes the
    reviewer was handed to that session as if the user had typed it, it refused, and nothing started the review."""
    from forge import thread
    db = env
    jid = _to_review(db)
    slug = session.status(db, jid)["slug"]
    thread.queue(db, "nikhil", slug, "make the lid blue")                         # the person typed while the crew worked
    got = thread.take_for_run(db, "nikhil", slug, "run-of-the-designers")
    assert got == ["make the lid blue"]                                           # their words reach the running session
    still = [m["text"] for m in db.messages.find({"slug": slug, "status": "queued"})]
    assert still == [session.REVIEW_WAKE]                                          # the review note waits for the runner
    assert runner.reviewing(db, "nikhil", slug)                                    # which starts a session that did not design it
