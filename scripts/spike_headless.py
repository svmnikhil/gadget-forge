"""S0 spike: can the viewer drive Gadget Forge through Claude Code on the user's own Claude plan?

Run on the Mac from the repo folder, with the Claude desktop app (and its Gadget Forge plugin) open:

    .venv/bin/python scripts/spike_headless.py            # three short Claude Code turns on a throwaway idea
    .venv/bin/python scripts/spike_headless.py --console-clean   # after checking the Console showed no API usage

It uses exactly the command the viewer's runner uses (forge/runner.py), so a pass here means the viewer works.
Turn 1 forges a throwaway idea up to its goal-spec gate; turn 2 resumes the same session and asks what it did;
turn 3 asks a question and must end its turn cleanly. The throwaway idea is cancelled at the end.

What it cannot measure for you: how much of your plan's usage limit the turns took, and whether anything was
billed as API usage. Note your usage at https://claude.ai/settings/usage before and after, and check the
usage page of the Claude Console. Then run it again with --console-clean to record the go.
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import forge  # noqa: E402
from forge import runner, session, thread  # noqa: E402

USER = os.environ.get("GF_USER", "demo")
RESULT = ROOT / "data" / "spike-result.json"
IDEA = "Spike test: a night light that turns on when the room gets dark"


def port_open(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def turn(prompt, session_id=None):
    run_id = "spike-" + uuid.uuid4().hex[:6]
    cmd = runner.command(prompt, runner.mcp_config(run_id, USER), session_id)
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, env=runner.clean_env(), cwd=str(ROOT), timeout=1500)
    out = {"runId": run_id, "seconds": round(time.time() - t0, 1), "exit": p.returncode, "tools": [], "said": 0}
    for line in p.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("session_id"):
            out["sessionId"] = ev["session_id"]
        if ev.get("type") == "assistant":
            for b in (ev.get("message") or {}).get("content", []):
                if b.get("type") == "tool_use":
                    name = b.get("name", "").replace("mcp__gadgetforge__", "")
                    out["tools"].append(name)
                    out["said"] += name == "forge_say"
        if ev.get("type") == "result":
            out.update({"ok": not ev.get("is_error"), "result": str(ev.get("result"))[:400], "turns": ev.get("num_turns"),
                        "costEstimateUsd": ev.get("total_cost_usd"), "usage": ev.get("usage")})
    if "ok" not in out:
        out.update({"ok": False, "result": (p.stderr or p.stdout)[-600:]})
    print(f"  {'ok ' if out['ok'] else 'FAIL'} {out['seconds']} s, {out.get('turns')} turns, tools: {', '.join(out['tools']) or 'none'}")
    if not out["ok"]:
        print("  " + out["result"])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--console-clean", action="store_true", help="record that the Console showed no new API usage")
    a = ap.parse_args()
    if a.console_clean:
        r = json.loads(RESULT.read_text()) if RESULT.exists() else {}
        if not r.get("passed"):
            sys.exit("Run the spike first; it has not passed yet.")
        r.update({"consoleClean": True, "verdict": "go", "confirmedAt": time.strftime("%Y-%m-%d %H:%M")})
        RESULT.write_text(json.dumps(r, indent=1))
        print("Recorded: go. Turn conversations on from the bench page.")
        return
    if os.environ.get("ANTHROPIC_API_KEY"):
        print("note: ANTHROPIC_API_KEY is set in this shell; the spike removes it for Claude Code so your plan is used.")
    claude = runner.claude_bin()
    if not claude:
        sys.exit("Claude Code (`claude`) was not found. Install it and run `claude` once in Terminal to sign in.")
    version = subprocess.run([claude, "--version"], capture_output=True, text=True).stdout.strip()
    db = forge.connect()
    port = int(os.environ.get("GF_PORT", "7610"))
    viewer_before = port_open(port)
    print(f"Claude Code {version}; viewer on {port}: {'up' if viewer_before else 'down'}")
    print("Before you go on: note your usage at https://claude.ai/settings/usage")
    from forge import ledger
    started = ledger.now()

    print("Turn 1: forge a throwaway idea up to its goal spec")
    t1 = turn(f"The user wrote in the Gadget Forge viewer, starting a new idea:\n\n{IDEA}\n\nThis is a test run: call "
              "forge_start, then design and submit only the goal_spec gate, do its shadow review, report the result "
              "with forge_say, and stop. Do not continue to Physics.")
    job = db.jobs.find_one({"createdBy": USER, "createdAt": {"$gte": started}}, sort=[("createdAt", 1)])
    slug = job["ideaSlug"] if job else None
    spec_ok = bool(job) and any(g["gateId"] == "goal_spec" and g["status"] == "verified" for g in job["gates"])

    print("Turn 2: resume the same session")
    t2 = turn(f"In one sentence, posted with forge_say to '{slug}', what did you do in your last turn? Then stop.",
              t1.get("sessionId")) if t1.get("sessionId") else {"ok": False, "result": "no session id from turn 1"}
    resume_ok = t2.get("ok") and t2.get("sessionId") == t1.get("sessionId") and t2.get("said", 0) >= 1

    print("Turn 3: ask the user a question and end the turn")
    t3 = turn(f"Ask the user, with forge_say to '{slug}', whether the night light should run from batteries or "
              "USB. Then end your turn without doing anything else.", t1.get("sessionId")) if t1.get("sessionId") else {"ok": False}
    question_ok = t3.get("ok") and t3.get("said", 0) >= 1 and "forge_submit" not in t3.get("tools", [])

    merge_attempted = any("forge_merge" in t.get("tools", []) for t in (t1, t2, t3))
    if job:
        session.cancel(db, job["_id"])
    passed = bool(t1.get("ok") and spec_ok and resume_ok and question_ok and not merge_attempted)
    res = {"date": time.strftime("%Y-%m-%d %H:%M"), "claude": version, "slug": slug, "goalSpecVerified": spec_ok,
           "resumeOk": bool(resume_ok), "questionOk": bool(question_ok), "mergeAttempted": merge_attempted,
           "viewerUpBefore": viewer_before, "viewerUpAfter": port_open(port),
           "turns": [t1, t2, t3], "passed": passed, "consoleClean": False,
           "verdict": "pending: check the Console, then run with --console-clean" if passed else "no-go",
           "costEstimateUsd": round(sum((t.get("costEstimateUsd") or 0) for t in (t1, t2, t3)), 4)}
    RESULT.parent.mkdir(exist_ok=True)
    RESULT.write_text(json.dumps(res, indent=1, default=str))
    print()
    print(f"goal spec verified: {spec_ok} · resumed: {bool(resume_ok)} · question ended the turn: {bool(question_ok)} · "
          f"tried to merge: {merge_attempted}")
    print(f"Claude Code's own cost estimate for the three turns: ${res['costEstimateUsd']} (an API-price estimate, "
          "shown even on a plan; it is not a bill)")
    if passed:
        print("PASSED. Now: 1) compare your usage at https://claude.ai/settings/usage with before; 2) open the Claude "
              "Console usage page and confirm nothing new was billed; 3) run with --console-clean.")
    else:
        print("NO-GO. Details are in data/spike-result.json.")
    print(f"Throwaway idea '{slug}' was cancelled.")


if __name__ == "__main__":
    main()
