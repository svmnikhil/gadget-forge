"""What happens to handed-off work: code judges it, code decides who applies it, code can undo it.

    judge()   after a handoff: bring the branch up to date with the target, run the full cascade, record the
              attempt, and on a pass let urgency decide: low is applied here, high waits for the director.
    apply()   merge the item's branch into the target with one merge commit, run the acceptance test once more
              on the result, and take the merge back out if it does not pass there.
    approve() / reject() / undo()   the director's three buttons.

No agent calls anything in this file.
"""
import sys
from pathlib import Path

from . import checks, queue, supervisor, urgency

ROOT = Path(__file__).resolve().parent.parent
MAX_FAULTS = 3


def capabilities():
    """Which acceptance environments can run on this computer. `live` and `bench` need a person to say so."""
    return ("unit", "mac") if sys.platform == "darwin" else ("unit",)


def _git(repo, *args, check=True):
    return supervisor._git(repo, *args, check=check)


def _note(db, item_id, who, what):
    db.work_items.update_one({"_id": item_id}, {"$push": {"decisions": {"who": who, "what": what, "at": queue.now()}}})


def _first_lines(res, n=4):
    return " | ".join(checks.render(res).splitlines()[:n])[:600]


def watching(db, item):
    """Tell the live feed as each check stage gets its numbers. Counts only."""
    from . import events
    events.emit(db, "check_started", "checks", to=item.get("element"), item=item["_id"])

    def on_stage(name, info):
        events.emit(db, "check", "checks", to=item.get("element"), item=item["_id"], stage=name,
                    tests=info.get("tests"), failed=info.get("failed"), files=info.get("files"),
                    unavailable=info.get("unavailable"))
    return on_stage


def watched(db, item, res):
    from . import events
    events.emit(db, "verdict", "checks", to=item.get("element"), item=item["_id"], verdict=res["verdict"],
                stage=res.get("stage"))


def bring_up_to_date(item, repo, worktrees=None):
    """If the target moved since the item branched, merge the target into the item's branch so the checks judge
    what would really land. Returns (base commit to check against, None) or (None, why it could not be done)."""
    head = _git(repo, "rev-parse", item.get("target") or "HEAD")
    if head == item["base"]:
        return head, None
    wt = Path(worktrees or supervisor.WORKTREES) / item["_id"]
    if not wt.exists():
        return None, "the item's worktree is gone"
    r = supervisor.subprocess.run(["git", *supervisor.GIT_ID, "merge", "--no-edit", "-q", head], cwd=str(wt),
                                  capture_output=True, text=True)
    if r.returncode != 0:
        _git(wt, "merge", "--abort", check=False)
        return None, f"it conflicts with what has landed on {item.get('target') or 'the target'} since it branched"
    return head, None


def judge(db, item, repo=None, worktrees=None, caps=None, log_dir=None):
    """Run for an item in `checking`. Returns the item as it stands afterwards."""
    repo = Path(repo or ROOT)
    item_id = item["_id"]
    if item["status"] != "checking":
        return item
    base, why = bring_up_to_date(item, repo, worktrees)
    if why:
        queue.record_attempt(db, item_id, item.get("approach"), item.get("model"), "fail")
        _set_last_attempt_summary(db, item_id, why)
        queue.transition(db, item_id, "examined", what=f"not applied: {why}")
        return _after_failure(db, item_id)
    if base != item["base"]:
        db.work_items.update_one({"_id": item_id}, {"$set": {"base": base}})
        item = db.work_items.find_one({"_id": item_id})
    res = checks.run(item, repo=repo, base=item["base"], branch=item["branch"],
                     capabilities=caps or capabilities(), log_dir=log_dir, on_stage=watching(db, item))
    watched(db, item, res)
    summary = _first_lines(res)
    queue.record_attempt(db, item_id, item.get("approach"), item.get("model"), res["verdict"], log_ref=res["log"],
                         unavailable=res["unavailable"])
    db.work_items.update_one({"_id": item_id}, {"$set": {"lastCheck": {"verdict": res["verdict"], "stage": res["stage"],
                             "summary": summary, "log": res["log"], "unavailable": res["unavailable"], "at": queue.now()}},
                             "$push": {"evidence": {"kind": "cascade", "ref": res["log"], "at": queue.now()}}})
    _set_last_attempt_summary(db, item_id, summary)
    if res["verdict"] == "fail":
        queue.transition(db, item_id, "examined", what=f"checks failed at {res['stage']}: {summary[:200]}")
        return _after_failure(db, item_id)
    if res["verdict"] == "fault" and not res["unavailable"]:
        faults = sum(1 for a in db.work_items.find_one({"_id": item_id})["attempts"] if a["verdict"] == "fault")
        queue.transition(db, item_id, "examined", what=f"the checks themselves broke (not counted): {summary[:200]}")
        if faults >= MAX_FAULTS:
            queue.block(db, item_id, "director", f"the checks broke {faults} times on this item; read {res['log']}")
        return db.work_items.find_one({"_id": item_id})
    # Passed, or passed everything that can run here. Code decides who applies it.
    item = db.work_items.find_one({"_id": item_id})
    if item.get("testBy") == "builder" and item.get("complexity") == "hard" and not item.get("testRead"):
        # The builder wrote this test. On hard work someone who did not write it reads it before anything lands.
        queue.transition(db, item_id, "designed", what="checks passed; the builder's test waits to be read", lease=None)
        return db.work_items.find_one({"_id": item_id})
    own_test = item["acceptance"]["test"] if item.get("testBy") == "builder" else None
    changed = [f for f in urgency.facts(repo, item["base"], item["branch"])
               if not (f["path"] == own_test and f["status"] == "A")]      # its own new test is not a change to the ruler
    verdict = urgency.classify(changed, item["element"], res,
                               failures=queue.failures(item), braked=urgency.braked(db))
    db.work_items.update_one({"_id": item_id}, {"$set": {"urgency": verdict["urgency"],
                                                        "urgencyReasons": verdict["reasons"],
                                                        "flags": verdict.get("flags", [])}})
    if verdict["urgency"] == "hold":
        from . import epoch as _epoch
        open_epoch = _epoch.current(db)
        if open_epoch and not open_epoch.get("endedAt"):
            # Built and checked, not merged: one yes or no for the whole batch when the epoch ends.
            queue.transition(db, item_id, "awaiting_director", held=open_epoch["_id"],
                             what="high urgency (held to the end of the epoch): " + "; ".join(verdict["reasons"])[:380])
            return db.work_items.find_one({"_id": item_id})
    if verdict["urgency"] in ("high", "hold"):                 # no epoch is open, so a held change is asked now
        queue.transition(db, item_id, "awaiting_director", what="high urgency: " + "; ".join(verdict["reasons"])[:400])
        return db.work_items.find_one({"_id": item_id})
    return apply(db, db.work_items.find_one({"_id": item_id}), repo, worktrees, who="code", caps=caps, log_dir=log_dir)


def _set_last_attempt_summary(db, item_id, summary):
    item = db.work_items.find_one({"_id": item_id})
    if item["attempts"]:
        item["attempts"][-1]["summary"] = summary
        db.work_items.update_one({"_id": item_id}, {"$set": {"attempts": item["attempts"]}})


def _after_failure(db, item_id):
    item = db.work_items.find_one({"_id": item_id})
    if queue.failures(item) >= urgency.MAX_FAILURES and item["status"] != "blocked":
        queue.block(db, item_id, "director", f"failed {queue.failures(item)} times; a person decides what happens next")
    return db.work_items.find_one({"_id": item_id})


def apply(db, item, repo=None, worktrees=None, who="code", caps=None, log_dir=None):
    """Merge to the target, then prove it there. `who` is 'code' for low urgency, 'director' after an approval."""
    repo = Path(repo or ROOT)
    item_id, target = item["_id"], item.get("target") or supervisor.target_branch(repo)
    if supervisor.target_branch(repo) != target:
        queue.block(db, item_id, "director", f"the main checkout is no longer on {target}; nothing was merged") \
            if item["status"] == "checking" else _note(db, item_id, "code", f"not merged: the main checkout is not on {target}")
        return db.work_items.find_one({"_id": item_id})
    r = supervisor.subprocess.run(["git", *supervisor.GIT_ID, "merge", "--no-ff", "--no-edit", "-q", "-m",
                                   f"swarm {item_id}: {item['title']}", item["branch"]], cwd=str(repo),
                                  capture_output=True, text=True)
    if r.returncode != 0:
        _git(repo, "merge", "--abort", check=False)
        said = (r.stderr.strip() or r.stdout.strip()).splitlines()
        why = f"the merge into {target} did not go through: {' '.join(said[-2:])[:200] or 'git gave no reason'}"
        if item["status"] == "checking":
            queue.block(db, item_id, "director", why)
        else:
            _note(db, item_id, "code", f"not merged: {why}")
        return db.work_items.find_one({"_id": item_id})
    merge = _git(repo, "rev-parse", "HEAD")
    queue.transition(db, item_id, "applied", who=who, what=f"merged into {target} as {merge[:7]}", applyCommit=merge)
    urgency.record(db, item["element"], applied=1)
    seen = checks.acceptance_at(item, merge, repo=repo, capabilities=caps or capabilities(), log_dir=log_dir)
    if seen["ran"] and not seen["passed"]:
        return undo(db, db.work_items.find_one({"_id": item_id}), repo, who="code",
                    why="the acceptance test did not pass on the target after the merge")
    if seen["ran"]:
        keep_acceptance_test(db, item, repo, merge)
    kind = "passes_on_target" if seen["ran"] else "not_run_on_target"
    db.work_items.update_one({"_id": item_id}, {"$push": {"evidence": {"kind": kind, "ref": seen.get("log"),
                                                                         "at": queue.now()}}})
    queue.transition(db, item_id, "observed", what="acceptance test passes on the target" if seen["ran"]
                     else f"merged; the acceptance test could not run here ({seen['why']})")
    queue.transition(db, item_id, "done", what="closed")
    supervisor.drop_worktree(item, repo, worktrees)
    return db.work_items.find_one({"_id": item_id})


def keep_acceptance_test(db, item, repo, merge):
    """Roadmap step 5: the frozen acceptance test that just passed on the target becomes a permanent test there.
    It is folded into the merge commit that landed the item, so one undo takes out the change and its test.
    Returns the commit the item is applied as: the amended one, or `merge` if the test could not be kept."""
    item_id, acc = item["_id"], item["acceptance"]
    path = repo / acc["test"]
    before = path.read_bytes() if path.exists() else None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(acc["source"])
    if not _git(repo, "status", "--porcelain", "--", acc["test"], check=False):
        return merge  # the target already has exactly this test
    added = supervisor.subprocess.run(["git", "add", "--", acc["test"]], cwd=str(repo), capture_output=True, text=True)
    r = added if added.returncode != 0 else supervisor.subprocess.run(
        ["git", *supervisor.GIT_ID, "commit", "--amend", "--no-edit", "-q", "--", acc["test"]], cwd=str(repo),
        capture_output=True, text=True)
    if r.returncode != 0 or _git(repo, "rev-parse", "HEAD^1", check=False) != _git(repo, "rev-parse", f"{merge}^1"):
        _git(repo, "reset", "-q", "--", acc["test"], check=False)
        path.unlink() if before is None else path.write_bytes(before)
        _note(db, item_id, "code", f"the acceptance test was not kept at {acc['test']}: {r.stderr.strip()[:200]}")
        return merge
    kept = _git(repo, "rev-parse", "HEAD")
    db.work_items.update_one({"_id": item_id}, {"$set": {"applyCommit": kept}})
    _note(db, item_id, "code", f"kept the acceptance test at {acc['test']} in the same commit, now {kept[:7]}")
    return kept


def undo(db, item, repo=None, who="director", why="undone by the director"):
    """Take an applied item back out with one revert commit. Counts against the element's revert brake."""
    repo = Path(repo or ROOT)
    item_id = item["_id"]
    if item["status"] not in ("applied", "observed", "done") or not item.get("applyCommit"):
        raise queue.QueueError(f"{item_id} is not applied; there is nothing to undo")
    r = supervisor.subprocess.run(["git", *supervisor.GIT_ID, "revert", "-m", "1", "--no-edit", item["applyCommit"]],
                                  cwd=str(repo), capture_output=True, text=True)
    if r.returncode != 0:
        _git(repo, "revert", "--abort", check=False)
        raise queue.QueueError(f"the revert did not go through cleanly; undo it by hand: {r.stderr.strip()[:200]}")
    queue.transition(db, item_id, "reverted", who=who, what=f"{why}; reverted as {_git(repo, 'rev-parse', 'HEAD')[:7]}",
                     revertCommit=_git(repo, "rev-parse", "HEAD"))
    urgency.record(db, item["element"], reverted=1)
    return db.work_items.find_one({"_id": item_id})


def approve(db, item_id, **_):
    """The director says yes. This only records the yes and returns at once: the page must not hang while code
    brings the change up to date, checks it again and merges it. The supervisor does that on its next tick
    (finish_approvals), whether or not the swarm is switched on."""
    item = db.work_items.find_one({"_id": item_id})
    if not item or item["status"] != "awaiting_director":
        raise queue.QueueError(f"{item_id} is not waiting for the director")
    if approved(item):
        raise queue.QueueError("You have already approved this. It is being checked against what has landed since, then merged.")
    _note(db, item_id, "director", "approved")
    return db.work_items.find_one({"_id": item_id})


def approved(item):
    """True when the director has said yes to the change as it now stands: an approval recorded after the last
    time code put it to them."""
    asked = said = -1
    for n, d in enumerate(item.get("decisions", [])):
        if d["who"] == "code" and d["what"].startswith("high urgency"):
            asked = n
        if d["who"] == "director" and d["what"] == "approved":
            said = n
    return item["status"] == "awaiting_director" and said > asked


def finish_approved(db, item, repo=None, worktrees=None, caps=None, log_dir=None):
    """Carry out an approval. Other work may have landed since the checks ran, so the change is first brought up
    to date; if that moved anything the full checks run again; only then is it merged. A change that no longer
    fits goes back to its builder and will be put to the director again: what they approved is not what would land."""
    repo, item_id = Path(repo or ROOT), item["_id"]
    base, why = bring_up_to_date(item, repo, worktrees)
    if why:
        queue.transition(db, item_id, "examined", card=None, cardTries=0, urgency=None, urgencyReasons=[],
                         what=f"approved, but not merged: {why}. It goes back to be rebuilt on top of that, and will "
                              "be put to the director again.")
        return db.work_items.find_one({"_id": item_id})
    if base != item["base"]:
        db.work_items.update_one({"_id": item_id}, {"$set": {"base": base}})
        item = db.work_items.find_one({"_id": item_id})
        res = checks.run(item, repo=repo, base=base, branch=item["branch"], capabilities=caps or capabilities(),
                         log_dir=log_dir, on_stage=watching(db, item))
        watched(db, item, res)
        summary = _first_lines(res)
        ok = res["verdict"] == "pass" or (res["verdict"] == "fault" and res["unavailable"])
        db.work_items.update_one({"_id": item_id}, {"$set": {"lastCheck": {
            "verdict": res["verdict"], "stage": res["stage"], "summary": summary, "log": res["log"],
            "unavailable": res["unavailable"], "at": queue.now()}},
            "$push": {"evidence": {"kind": "cascade_after_approval", "ref": res["log"], "at": queue.now()}}})
        if not ok:
            queue.transition(db, item_id, "examined", card=None, cardTries=0, urgency=None, urgencyReasons=[],
                             what=f"approved, but not merged: with what has landed since, the checks no longer pass "
                                  f"({summary[:160]}). It goes back to be rebuilt.")
            return db.work_items.find_one({"_id": item_id})
    out = apply(db, db.work_items.find_one({"_id": item_id}), repo, worktrees, who="director", caps=caps, log_dir=log_dir)
    if out["status"] == "awaiting_director":         # the merge itself refused: do not try again every tick
        _note(db, item_id, "code", "high urgency: the approved merge did not go through; it needs a look")
    return out


def finish_approvals(db, **kw):
    return [finish_approved(db, i, **kw) for i in db.work_items.find({"status": "awaiting_director", "lease": None})
            if approved(i)]


def reject(db, item_id, note, repo=None, worktrees=None):
    item = db.work_items.find_one({"_id": item_id})
    if not item or item["status"] != "awaiting_director":
        raise queue.QueueError(f"{item_id} is not waiting for the director")
    if not (note or "").strip():
        raise queue.QueueError("say why, so the next attempt knows")
    queue.transition(db, item_id, "released", who="director", what=f"rejected by the director: {note[:400]}",
                     release={"reason": "director_rejected", "note": note, "children": []})
    supervisor.drop_worktree(item, repo, worktrees)
    return db.work_items.find_one({"_id": item_id})


def after_turn(db, item, turn, **kw):
    """The supervisor calls this when a turn ends having moved its item."""
    if item and item["status"] == "checking":
        return judge(db, item, **kw)
    if item and item["status"] == "released":
        supervisor.drop_worktree(item, kw.get("repo"), kw.get("worktrees"))
    return item
