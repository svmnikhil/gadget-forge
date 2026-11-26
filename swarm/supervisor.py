"""The swarm's supervisor: one headless Claude Code turn at a time, on the user's own Claude plan.

It lives in the viewer process beside the conversation runner. Each tick it reaps lapsed leases, and if
the swarm is on, nothing is running and no person is waiting, it picks the next ready item and runs one
turn for it: a fresh session (never --resume), in a git worktree, on the model the item's grade calls
for, with the tool profile of the agent whose turn it is. What carries over between turns is on disk
and in the queue: the agent's brief and notebook, the graveyard, the item's history.

What each agent can touch is enforced by Claude Code's own controls, as found in step 0 on 2026-11-24
(Claude Code 2.1.308, data/sw1-step0.json):
  --restricted            removes Bash and the other code-running tools and WebFetch, confines the file tools
                          to the working directory, ignores user, project and local settings files
  --tools                 the only built-in tools the session has
  --permission-prompts none   anything that would ask for permission is denied
  --strict-mcp-config     only Gadget Forge's own MCP server, with only the swarm_* tools allowed
No agent has a shell. The brief wanted element agents to run python, tests and git; a shell that can run
python can read any file the user can, so that limit cannot be enforced and the capability is left off.
Tests run through swarm_run (code, from main's trusted copy) and code makes every commit.

No agent can read a secret: every session's working directory is a worktree under .loop/worktrees/, which
holds tracked files only (.env and data/ are not tracked), and the file tools are confined to it.
"""
import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

import yaml

from forge import runner as forge_runner

from . import events, queue
from .gate import GATE

ROOT = Path(__file__).resolve().parent.parent
TURNS = ROOT / "data" / "swarm" / "turns"
WORKTREES = ROOT / ".loop" / "worktrees"
STEP0 = ROOT / "data" / "sw1-step0.json"
PROBE = ROOT / "data" / "sw1-profile-probe.json"
SERVER = forge_runner.SERVER
SWARM_TOOLS = ["swarm_brief", "swarm_submit", "swarm_run"]
READ = ["Read", "Glob", "Grep"]
# What each agent's session is given. Nothing here includes a shell.
PROFILES = {
    "conductor": {"tools": READ, "writes": False},
    "examiner": {"tools": READ, "writes": False},
    "platform": {"tools": READ + ["Edit", "Write"], "writes": True},
    "viewer": {"tools": READ + ["Edit", "Write"], "writes": True},
    "shell": {"tools": READ + ["Edit", "Write"], "writes": True},
    "catalogue": {"tools": READ + ["Edit", "Write"], "writes": True},
    # Reads the web, writes only schema-checked records through swarm_submit. Not started in SW1.
    "corpus": {"tools": ["WebFetch", "WebSearch"], "writes": False, "off": True},
}
NEVER = ["Bash", "BashOutput", "KillShell", "NotebookEdit", "Task", "Agent", "MultiEdit",
         f"mcp__{SERVER}__forge_merge", f"mcp__{SERVER}__forge_set_bench", f"mcp__{SERVER}__forge_start",
         f"mcp__{SERVER}__forge_submit", f"mcp__{SERVER}__forge_cancel"]
GIT_ID = ["-c", "user.name=Gadget Forge swarm", "-c", "user.email=swarm@gadgetforge.local"]
DAY = __import__("datetime").timedelta(hours=24)
MAX_TURNS_PER_DAY = 150
QUIET_S = int(queue.LAPSE_AFTER.total_seconds())
CAP_S = int(queue.HARD_CAP.total_seconds())


class SwarmError(RuntimeError):
    pass


def load_models(path=None):
    return yaml.safe_load(Path(path or ROOT / "swarm" / "models.yaml").read_text())


def touches_ruler(item):
    from . import urgency
    return item["element"] == "evaluation" or any(urgency._match(f, urgency.RULER) for f in item.get("files", []))


def model_for(item, agent, models=None):
    """The model a turn runs on. Conductor, Examiner and anything touching the ruler: the hard model.
    Otherwise the item's grade, moved up one step for every two counted failures on the current model."""
    models = models or load_models()
    grades, ladder = models["grades"], models["escalation"]
    if agent in models["always_hard"] or touches_ruler(item):
        return grades["hard"]
    step = ladder.index(item.get("complexity") or "hard")
    need = models["failures_before_escalating"]
    while step < len(ladder) - 1:
        failed = sum(1 for a in item.get("attempts", []) if a.get("counts") and a.get("model") == grades[ladder[step]])
        if failed < need:
            break
        step += 1
    return grades[ladder[step]]


def required_model_ok(models=None, step0=None):
    """(ok, why). The swarm starts only when step 0 showed the required model can be selected here."""
    models = models or load_models()
    f = Path(step0 or STEP0)
    if not f.exists():
        return False, "step 0 has not been run on this computer (scripts/sw1_step0.command)"
    seen = (json.loads(f.read_text()).get("models") or {}).get(models["required"]) or {}
    if not seen.get("ok") or models["required"] not in (seen.get("answeredBy") or []):
        return False, f"{models['required']} could not be selected on this computer; the swarm does not substitute a model"
    return True, ""


def profiles_proven(probe=None):
    """(ok, why). The profiles are only words until the probe has shown this computer's Claude Code holds them."""
    f = Path(probe or PROBE)
    if not f.exists():
        return False, "the profile probe has not been run on this computer (scripts/sw1_profile_probe.command)"
    if not json.loads(f.read_text()).get("passed"):
        return False, "the profile probe did not pass: a session was not held inside its profile"
    return True, ""


def turn_for(item):
    """(agent, working status or None) for the item's next turn, or None when no turn applies."""
    if item["status"] in ("awaiting_director", "blocked"):
        return "conductor", None           # only ever to write the director's card (queue.needs_card)
    if item["status"] == "queued":
        return "conductor", None
    if item["status"] == "designed":       # a hard item's test, written by its builder, waits to be read
        return ("conductor" if item.get("testBy") == "builder" else "examiner"), None
    if item["status"] == "examined":
        return item["element"], "preflight"
    return None


def agent_text(agent):
    """The agent's standing brief and its notebook, read fresh every turn."""
    from . import tools
    brief, book = ROOT / "swarm" / "agents" / agent / "brief.md", tools.notebook_path(agent)
    parts = [brief.read_text().strip()] if brief.exists() else [f"You are the {agent} agent of the Gadget Forge swarm."]
    if book.exists():
        parts.append("# Your notebook from earlier turns\n\n" + book.read_text().strip())
    return "\n\n".join(parts)


def mcp_config(turn_id, agent, item_id, worktree, user):
    d = TURNS / turn_id
    d.mkdir(parents=True, exist_ok=True)
    cfg = {"mcpServers": {SERVER: {"command": "bash", "args": [str(ROOT / "plugin" / "gadgetforge" / "server-launch.sh")],
                                   "env": {"GADGETFORGE_HOME": str(ROOT), "GF_SOURCE": "swarm", "GF_USER": user,
                                           "GF_SWARM_TURN": turn_id, "GF_SWARM_AGENT": agent, "GF_SWARM_ITEM": item_id,
                                           "GF_SWARM_WORKTREE": str(worktree)}}}}
    p = d / "mcp.json"
    p.write_text(json.dumps(cfg, indent=1))
    return p


def command(agent, prompt, config_path, model, claude=None):
    """The exact command for one swarm turn. No --resume: every turn is a fresh session."""
    profile = PROFILES[agent]
    if profile.get("off"):
        raise SwarmError(f"the {agent} agent is not started in SW1")
    tools = list(profile["tools"])
    allowed = tools + forge_runner.tool_names(SWARM_TOOLS)
    return [claude or forge_runner.claude_bin() or "claude", "-p", prompt,
            "--output-format", "stream-json", "--verbose", "--model", model,
            "--restricted", "--tools", ",".join(tools),
            "--mcp-config", str(config_path), "--strict-mcp-config",
            "--allowedTools", ",".join(allowed),
            "--disallowedTools", ",".join(NEVER + [t for t in ("Edit", "Write", "WebFetch", "WebSearch") if t not in tools]),
            "--permission-prompts", "none", "--no-session-persistence",
            "--append-system-prompt", agent_text(agent)]


def prompt_for(agent, item):
    return (f"You are the {agent} agent of the Gadget Forge swarm, working on item {item['_id']}: {item['title']}.\n"
            f"Call swarm_brief with agent '{agent}' and item '{item['_id']}' and do exactly what it says. "
            "Report only through swarm_submit. You have no shell: use swarm_run to run a check.")


# -- git: code makes every worktree and every commit ------------------------------------------------------

def _git(cwd, *args, check=True):
    r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
    if check and r.returncode != 0:
        raise SwarmError(f"git {' '.join(args[:3])}: {r.stderr.strip()[:200]}")
    return r.stdout.strip()


def target_branch(repo=None):
    return _git(repo or ROOT, "rev-parse", "--abbrev-ref", "HEAD")


def ensure_worktree(item, repo=None, root=None):
    """The item's own worktree and branch, made from the tip of the branch the main checkout is on.
    Returns (path, base commit, branch). Made once per item and reused by its later turns."""
    repo, root = Path(repo or ROOT), Path(root or WORKTREES)
    path, branch = root / item["_id"], f"swarm/{item['_id']}"
    if path.exists():
        return path, item.get("base") or _git(repo, "merge-base", "HEAD", branch), branch
    root.mkdir(parents=True, exist_ok=True)
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "worktree", "add", "-q", "-b", branch, str(path), base)
    return path, base, branch


def reading_worktree(repo=None, root=None):
    """A detached copy of the current tip for agents that only read (Conductor, Examiner). Tracked files only."""
    repo, root = Path(repo or ROOT), Path(root or WORKTREES)
    path, head = root / "_read", _git(repo or ROOT, "rev-parse", "HEAD")
    if not path.exists():
        root.mkdir(parents=True, exist_ok=True)
        _git(repo, "worktree", "add", "-q", "--detach", str(path), head)
    else:
        _git(path, "checkout", "-q", "--detach", head)
    return path


def snapshot(worktree, message):
    """Commit whatever the turn changed in its worktree. Returns the commit, or None when nothing changed."""
    _git(worktree, "add", "-A")
    if not _git(worktree, "status", "--porcelain"):
        return None
    _git(worktree, *GIT_ID, "commit", "-q", "-m", message)
    return _git(worktree, "rev-parse", "HEAD")


def drop_worktree(item, repo=None, root=None):
    """Remove the item's worktree when the item closes. The branch stays as the record of what was built."""
    repo, path = Path(repo or ROOT), Path(root or WORKTREES) / item["_id"]
    if path.exists():
        _git(repo, "worktree", "remove", "--force", str(path), check=False)
    _git(repo, "worktree", "prune", check=False)


def _stop(proc):
    """Stop a session and everything it started (its MCP server included): it runs in its own process group."""
    import signal
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        proc.terminate()


def restart_viewer():
    """Start the viewer again on the code now on disk, in place of this process. Checks first that the new code
    imports; if it does not, returns why and changes nothing."""
    import sys
    probe = subprocess.run([sys.executable, "-c", "import api.app, swarm.supervisor, swarm.apply, gadgetforge.mcp_server"],
                           cwd=str(ROOT), capture_output=True, text=True, timeout=120,
                           env={**os.environ, "GF_NO_BROWSER": "1"})
    if probe.returncode != 0:
        return (probe.stderr.strip().splitlines() or ["the new code does not import"])[-1][:240]
    print("[gadgetforge swarm] new code has landed; restarting the viewer on it", flush=True)
    os.environ["GF_NO_BROWSER"] = "1"
    os.chdir(str(ROOT))
    os.execv(sys.executable, [sys.executable, "-m", "gadgetforge"])


# -- the supervisor ---------------------------------------------------------------------------------------

def touched(args, cwd):
    """Which file a tool call names, and whose it is, for the live map on the Swarm page. A path only: never the
    file's text, never a search pattern, and nothing outside the worktree."""
    from . import elements
    path = (args or {}).get("file_path") or (args or {}).get("path") if isinstance(args, dict) else None
    if not isinstance(path, str) or not path:
        return {}
    try:
        rel = Path(path).resolve().relative_to(Path(cwd).resolve()).as_posix() if Path(path).is_absolute() else path
    except ValueError:
        return {}
    if rel in ("", ".") or queue.SECRET_SHAPED.search(rel):
        return {}
    try:
        return {"path": rel[:200], "element": elements.owner(rel)}
    except Exception:
        return {"path": rel[:200], "element": None}


class Supervisor:
    def __init__(self, db_factory, user="demo", poll_s=5.0, repo=None, worktrees=None, quiet_s=QUIET_S, cap_s=CAP_S,
                 gate=GATE, models=None, step0=None, after=None, probe=None,
                 plans=True, restart=None):
        self.db_factory, self.user, self.poll_s = db_factory, user, poll_s
        self.repo, self.worktrees = Path(repo or ROOT), Path(worktrees or WORKTREES)
        self.quiet_s, self.cap_s, self.gate = quiet_s, cap_s, gate
        self.models, self.step0 = models or load_models(), step0
        self.probe = probe
        self.plans = plans                 # give the Conductor a planning turn when the queue runs dry
        self.restart = restart             # callable that restarts the process on the code now on disk
        self.boot = _git(self.repo, "rev-parse", "HEAD", check=False) if restart else None
        self.idle_why = None
        if after is None:
            from . import apply as _apply
            after = lambda db, item, turn: _apply.after_turn(db, item, turn, repo=self.repo, worktrees=self.worktrees)  # noqa: E731
        self.after = after                 # called as after(db, item, turn) once a turn ends: code judges here
        self.current = None                # {"turn", "item", "agent", "model", "startedAt", "proc"}
        self._stop = False

    # -- settings -------------------------------------------------------------------------------------
    def enabled(self, db):
        return bool((db.settings.find_one({"_id": "swarm"}) or {}).get("enabled"))     # starts paused

    def can_start(self):
        for ok, why in (required_model_ok(self.models, self.step0), profiles_proven(self.probe)):
            if not ok:
                return False, why
        return True, ""

    def set_enabled(self, db, on):
        if on:
            ok, why = self.can_start()
            if not ok:
                raise SwarmError(why)
            if not forge_runner.claude_bin():
                raise SwarmError("Claude Code is not installed on this computer")
        db.settings.update_one({"_id": "swarm"}, {"$set": {"enabled": bool(on), "pausedWhy": None}}, upsert=True)
        events.emit(db, "switched", "you", to="supervisor", on=bool(on))

    def status(self, db):
        ok, why = self.can_start()
        cur = {k: v for k, v in (self.current or {}).items() if k != "proc"} or None
        paused = (db.settings.find_one({"_id": "swarm"}) or {}).get("pausedWhy") if not self.enabled(db) else None
        return {"enabled": self.enabled(db), "canStart": ok, "whyNot": why, "pausedWhy": paused, "current": cur,
                "idleWhy": self.idle_why, "turnsToday": db.swarm_turns.count_documents({"startedAt": {"$gte": queue.now() - DAY}}),
                "maxTurnsPerDay": self.max_turns_per_day(db),
                "gate": self.gate.state(), "target": target_branch(self.repo)}

    # -- loop -----------------------------------------------------------------------------------------
    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="gf-swarm").start()

    def _loop(self):
        while not self._stop:
            try:
                self.tick(self.db_factory())
            except Exception as e:          # the loop must survive a bad row or a database blip
                print(f"[gadgetforge swarm] {type(e).__name__}: {e}", flush=True)
            time.sleep(self.poll_s)

    def tick(self, db):
        """Reap, then run at most one turn. Returns the turn record, or None when no turn ran."""
        queue.reap(db)
        queue.tend(db)
        self._finish_approvals(db)            # the director's yes is carried out even while the swarm is paused
        if not self.enabled(db) or self.current:
            return None
        if self._epoch_stops(db):
            return None
        if self.restart and self.stale() and self.gate.try_swarm("restart"):
            try:
                why = self.restart()          # does not return when it works: the process starts again on new code
            finally:
                self.gate.release()
            self._pause(db, f"new code has landed but the viewer could not restart on it: {why}")
            return None
        used = db.swarm_turns.count_documents({"startedAt": {"$gte": queue.now() - DAY}})
        if used >= self.max_turns_per_day(db):
            self._pause(db, f"{used} turns in the last 24 hours, which is the cap; raise it or start again tomorrow")
            return None
        # What the director is waiting to read comes first: cards, then plain lines for the brief, then the work.
        if self.plans:
            queue.catchup_item(db)
        ready = queue.needs_card(db) + sorted(queue.next_ready(db), key=lambda i: i.get("kind") != "catchup")
        if not ready and self.plans:
            ok, why = queue.may_plan(db)
            self.idle_why = None if ok else why
            if ok:
                ready = [queue.plan_item(db)]
        for item in ready:
            plan = turn_for(item)
            if not plan:
                continue
            agent, working = plan
            if agent not in PROFILES or PROFILES[agent].get("off"):
                queue.block(db, item["_id"], "dependency", f"no {agent} agent is running yet")
                continue
            if not self.gate.try_swarm(item["_id"]):
                return None                 # a person's turn is running or waiting: the swarm stands back
            try:
                return self.run_turn(db, item, agent, working)
            finally:
                self.current = None
                self.gate.release()
        return None

    def _epoch_stops(self, db):
        """True when the epoch says no more work now: it has ended (the director's decisions wait), it has just
        reached its end, or a tripwire has gone. Each pauses the swarm and says why."""
        from . import epoch as _epoch
        e = _epoch.current(db)
        if not e:
            return False
        if e.get("endedAt"):
            self._pause(db, "the epoch has ended; keep or undo it, then name the next target")
            return True
        why = _epoch.should_end(db, e)
        if why:
            _epoch.end(db, e, why, repo=self.repo)
            self._pause(db, f"the epoch has ended: {why}. Your decisions are waiting")
            return True
        key = (db.work_items.count_documents({"status": {"$in": ["applied", "observed", "done", "reverted"]}}),
               _git(self.repo, "rev-parse", "HEAD", check=False))
        if key == getattr(self, "_trip_key", None):
            return False
        self._trip_key = key
        trip = _epoch.tripwire(db, e, repo=self.repo, suite=self.main_suite)
        if trip:
            self._pause(db, f"tripwire: {trip}")
            return True
        return False

    def main_suite(self):
        """The tests, run on the main checkout as it stands. Returns how many failed."""
        from . import checks
        logs = self.repo / "data" / "swarm" / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        log = logs / f"main-suite-{time.strftime('%Y%m%d-%H%M%S')}.log"
        log.write_text("the suite on the main checkout\n")
        try:
            return int(checks._pytest(self.repo, ["tests"], log, "suite", 900)["failed"])
        except Exception:
            return 0                              # a harness that cannot run is not a failing suite

    def _finish_approvals(self, db):
        from . import apply as _apply
        if self.current or not any(_apply.approved(i) for i in db.work_items.find({"status": "awaiting_director"})):
            return
        if not self.gate.try_swarm("approval"):
            return
        try:
            self.current = {"turn": None, "item": "approved changes", "agent": "code", "model": "none",
                            "startedAt": queue.now()}
            _apply.finish_approvals(db, repo=self.repo, worktrees=self.worktrees)
        finally:
            self.current = None
            self.gate.release()

    def _pause(self, db, why):
        db.settings.update_one({"_id": "swarm"}, {"$set": {"enabled": False, "pausedWhy": why[:300]}}, upsert=True)
        events.emit(db, "paused", "supervisor", to="you", why=why[:160])

    def max_turns_per_day(self, db):
        return int((db.settings.find_one({"_id": "swarm"}) or {}).get("maxTurnsPerDay") or MAX_TURNS_PER_DAY)

    def stale(self):
        """True when code this process is running has changed on disk since it started: the swarm merges its
        own improvements, and a process keeps running what it loaded."""
        if not self.boot:
            return False
        head = _git(self.repo, "rev-parse", "HEAD", check=False)
        if not head or head == self.boot:
            return False
        changed = _git(self.repo, "diff", "--name-only", self.boot, head, check=False).splitlines()
        return any(f.endswith(".py") and f.split("/")[0] in ("api", "forge", "gadgetforge", "swarm") for f in changed)

    # -- one turn -------------------------------------------------------------------------------------
    def run_turn(self, db, item, agent, working):
        turn_id = "T-" + uuid.uuid4().hex[:10]
        model = model_for(item, agent, self.models)
        started = queue.now()
        turn = {"_id": turn_id, "item": item["_id"], "agent": agent, "model": model, "status": "running",
                "startedAt": started, "tools": [], "log": str(TURNS / turn_id)}
        db.swarm_turns.insert_one(turn)
        events.emit(db, "turn_started", "supervisor", to=agent, item=item["_id"], turn=turn_id, model=model,
                    element=item.get("element"))
        self.current = {"turn": turn_id, "item": item["_id"], "agent": agent, "model": model, "startedAt": started}
        try:
            if PROFILES[agent]["writes"]:
                worktree, base, branch = ensure_worktree(item, self.repo, self.worktrees)
                db.work_items.update_one({"_id": item["_id"]}, {"$set": {"base": base, "branch": branch, "model": model,
                                                                        "target": target_branch(self.repo)}})
            else:
                worktree = reading_worktree(self.repo, self.worktrees)
            queue.take(db, item["_id"], turn_id, working)
        except (SwarmError, queue.QueueError) as e:
            return self._end(db, turn_id, item, "error", str(e), None)
        prompt = prompt_for(agent, item)
        cmd = command(agent, prompt, mcp_config(turn_id, agent, item["_id"], worktree, self.user), model)
        d = TURNS / turn_id
        (d / "prompt.txt").write_text(prompt)
        (d / "command.json").write_text(json.dumps({"cmd": cmd[:2] + ["<prompt>"] + cmd[3:-1] + ["<agent brief>"],
                                                    "cwd": str(worktree), "at": started.isoformat()}, indent=1))
        result, err, stalled = self._drive(db, cmd, worktree, d, turn_id, item["_id"])
        commit = None
        if PROFILES[agent]["writes"]:
            try:
                commit = snapshot(worktree, f"swarm {item['_id']}: {agent} turn {turn_id}")
            except SwarmError as e:
                err = (err or []) + [str(e)]
        if stalled:
            how = queue.stall(db, item["_id"], f"turn {turn_id} {stalled}")
            return self._end(db, turn_id, item, "stalled", f"{stalled}; item {how}", result, commit)
        ok = bool(result) and not result.get("is_error")
        why = None if ok else ((result or {}).get("result") or " ".join(err or []) or "Claude Code stopped without a result")
        now = db.work_items.find_one({"_id": item["_id"]})
        moved = now["status"] not in (item["status"], "preflight", "building")
        if item["status"] in ("awaiting_director", "blocked"):
            # A card turn. It never moves the item and never counts as a stall: with no card after two tries the
            # page shows what code knows and the item's own words.
            if (now.get("lease") or {}).get("holder") == turn_id:
                db.work_items.update_one({"_id": item["_id"]}, {"$set": {"lease": None}, "$inc": {"cardTries": 1}})
            return self._end(db, turn_id, item, "done" if ok and now.get("card") else "error",
                             None if now.get("card") else (why or "ended without a card"), result, commit)
        if not ok or not moved:
            # The session failed, or ended without submitting what its turn was for. Either way the item goes
            # back to where it waited and the stall is counted, so a second one blocks it with its log.
            reason = f"turn {turn_id} failed: {str(why)[:120]}" if not ok else f"turn {turn_id} ended without submitting"
            if (now.get("lease") or {}).get("holder") == turn_id or now["status"] in queue.WORKING:
                how = queue.stall(db, item["_id"], reason)
                why = f"{why or 'no submission'}; item {how}"
            if not ok and any(h in str(why).lower() for h in forge_runner.AUTH_HINTS + ("usage limit", "rate limit")):
                db.settings.update_one({"_id": "swarm"}, {"$set": {"enabled": False, "pausedWhy": str(why)[:300]}},
                                       upsert=True)        # signed out or out of allowance: pause, do not burn stalls
            return self._end(db, turn_id, item, "done" if ok else "error", why, result, commit)
        if (now.get("lease") or {}).get("holder") == turn_id:
            queue.give_back(db, item["_id"], turn_id)
        out = self._end(db, turn_id, item, "done", None, result, commit)
        if self.after:
            self.after(db, db.work_items.find_one({"_id": item["_id"]}), out)
        return out

    def _drive(self, db, cmd, cwd, d, turn_id, item_id):
        """Run the session, log its stream, renew the lease while it talks, stop it when it goes quiet or
        reaches the cap. Returns (result event, stderr tail, None | why it was stopped)."""
        result, stalled, last, t0, renewed = None, None, [time.time()], time.time(), [time.time()]
        log = (d / "stream.jsonl").open("w")
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                    text=True, env=forge_runner.clean_env(), cwd=str(cwd), start_new_session=True)
        except OSError as e:
            log.close()
            return None, [f"{type(e).__name__}: {e}"], None
        self.current["proc"] = proc
        why = []

        def watch():
            while proc.poll() is None:
                now = time.time()
                if now - last[0] >= self.quiet_s:
                    why.append(f"went quiet for {self.quiet_s} s")
                elif now - t0 >= self.cap_s:
                    why.append(f"reached the {self.cap_s} s cap")
                if why:
                    _stop(proc)
                    return
                time.sleep(min(1.0, self.quiet_s / 4))
        threading.Thread(target=watch, daemon=True).start()
        for line in proc.stdout:
            log.write(line)
            last[0] = time.time()
            if last[0] - renewed[0] >= 60:
                renewed[0] = last[0]
                try:
                    queue.renew(db, item_id, turn_id)
                except queue.QueueError:
                    pass
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "assistant":
                for block in (ev.get("message") or {}).get("content", []):
                    if block.get("type") == "tool_use":
                        tool = {"name": block.get("name", "").replace(f"mcp__{SERVER}__", ""), "at": queue.now(),
                                **touched(block.get("input"), cwd)}
                        db.swarm_turns.update_one({"_id": turn_id}, {"$push": {"tools": tool}})
                        events.emit(db, "tool", self.current.get("agent"), to=tool.get("element"), item=item_id,
                                    turn=turn_id, name=tool["name"], path=tool.get("path"))
            if ev.get("type") == "result":
                result = ev
        err = proc.stderr.read().splitlines()[-8:]
        proc.wait()
        log.close()
        stalled = why[0] if why else None
        return result, err, stalled

    def _end(self, db, turn_id, item, status, why, result, commit=None):
        upd = {"status": status, "endedAt": queue.now(), "why": (why or None) and str(why)[:500], "commit": commit}
        if result:
            upd.update({"turns": result.get("num_turns"), "durationMs": result.get("duration_ms"),
                        "costEstimateUsd": result.get("total_cost_usd"), "usage": result.get("usage")})
        db.swarm_turns.update_one({"_id": turn_id}, {"$set": upd})
        out = db.swarm_turns.find_one({"_id": turn_id})
        events.emit(db, "turn_ended", out.get("agent"), to="supervisor", item=item["_id"], turn=turn_id, status=status,
                    cost=round(float(upd.get("costEstimateUsd") or 0), 2))
        (TURNS / turn_id).mkdir(parents=True, exist_ok=True)
        (TURNS / turn_id / "result.json").write_text(json.dumps(out, indent=1, default=str))
        return out

    def stop_turn(self):
        proc = (self.current or {}).get("proc")
        if proc:
            _stop(proc)
            return True
        return False
