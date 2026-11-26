"""The check cascade: the only thing that decides whether an item's work passes. Agents never do.

Run from a trusted copy. The tests come from a clean checkout of the commit the item branched from,
with only the item's permitted files laid over it from the item's branch, and the acceptance test
written from the frozen text held in the queue. A branch cannot change the checks that judge it.

Order, stopping at the first failure:
    scope -> acceptance test (in its named environment) -> the element's own tests -> the full suite
    -> fast scorecard sample (a stub until SW2: "not yet measured")

Verdicts: pass, fail, fault. A fault is the check itself breaking (git, a crash, a timeout of the
harness) or a check that cannot run in this environment; it is never counted against the item and it
is never a pass.

    python -m swarm.checks --item W-1a2b3c4d [--fast]
"""
import random
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

from . import elements, queue

ROOT = Path(__file__).resolve().parent.parent
MAX_LINES = 15
FAST_SEED = 20261124
FAST_SAMPLE = 12
STAGES = ("scope", "acceptance", "element", "suite", "scorecard")


class Fault(Exception):
    """The harness broke. Not the item's doing."""


def _git(repo, *args, binary=False):
    r = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=not binary)
    if r.returncode != 0:
        err = r.stderr if not binary else r.stderr.decode(errors="replace")
        raise Fault(f"git {' '.join(args[:3])}: {err.strip()[:200]}")
    return r.stdout


def changed_files(repo, base, branch):
    """[(status letter, path)] between the base commit and the branch tip. Renames show as delete + add."""
    out = _git(repo, "diff", "--name-status", "--no-renames", base, branch)
    return [tuple(line.split("\t", 1)) for line in out.splitlines() if line]


def trusted_map(repo, base):
    """The element map as it was on the base commit, so a branch cannot re-assign a file to itself."""
    raw = yaml.safe_load(_git(repo, "show", f"{base}:swarm/elements.yaml"))["elements"]
    return {n: {"files": [elements._regex(p) for p in (s or {}).get("files", [])],
                "tests": list((s or {}).get("tests", []))} for n, s in raw.items()}


def scope(item, changed, emap):
    """Reasons the change is out of bounds; empty when it is in scope."""
    errors = []
    allowed, acc = set(item["files"]), item["acceptance"]
    if not queue.acceptance_intact(item):
        errors.append(f"{acc['test']}: the acceptance test no longer matches the hash frozen when it was examined")
    if not changed:
        errors.append("the branch changes nothing")
    for _, path in changed:
        if path == acc["test"]:
            if item.get("testBy") != "builder":   # a builder's own test is frozen by code at the handoff; that copy is judged
                errors.append(f"{path}: the build changed its own acceptance test")
        elif path not in allowed:
            errors.append(f"{path}: not one of the files this item may change")
        elif "evaluation" in elements.owners(path, emap) and item["element"] != "evaluation":
            errors.append(f"{path}: owned by evaluation; only an evaluation item may change it")
    return errors


def build_tree(repo, base, branch, item, changed):
    """The trusted copy: base commit + the item's permitted files from the branch + the frozen acceptance test."""
    tree = Path(tempfile.mkdtemp(prefix="gf-check-"))
    _git(repo, "worktree", "add", "--detach", "--force", str(tree), base)
    allowed = set(item["files"])
    for status, path in changed:
        if path not in allowed:
            continue                      # scope has already failed such a change; never let it into the copy
        target = tree / path
        if status == "D":
            target.unlink(missing_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(_git(repo, "show", f"{branch}:{path}", binary=True))
    acc = tree / item["acceptance"]["test"]
    acc.parent.mkdir(parents=True, exist_ok=True)
    acc.write_text(item["acceptance"]["source"])
    return tree


def drop_tree(repo, tree):
    subprocess.run(["git", "worktree", "remove", "--force", str(tree)], cwd=str(repo), capture_output=True)
    shutil.rmtree(tree, ignore_errors=True)
    subprocess.run(["git", "worktree", "prune"], cwd=str(repo), capture_output=True)


def _pytest(tree, targets, log, label, timeout, extra=()):
    """Run pytest in the trusted copy. Returns {tests, failed, errors: [(name, reason)], code}."""
    report = Path(tempfile.mkstemp(prefix="gf-junit-", suffix=".xml")[1])
    cmd = [sys.executable, "-m", "pytest", *targets, "-q", "-p", "no:cacheprovider", "--tb=short",
           f"--junitxml={report}", *extra]
    env = {"PATH": __import__("os").environ.get("PATH", ""), "HOME": __import__("os").environ.get("HOME", ""),
           "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(tree)}
    try:
        p = subprocess.run(cmd, cwd=str(tree), capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        raise Fault(f"{label}: the test run did not finish in {timeout} s")
    except OSError as e:
        raise Fault(f"{label}: could not start the test runner: {e}")
    with open(log, "a") as f:
        f.write(f"\n===== {label}: {' '.join(cmd[3:])}\n{p.stdout}\n{p.stderr}\n")
    # 0 passed, 1 tests failed, 5 nothing collected; 2 is also what a test that cannot be imported gives
    # (the usual sign of a feature that does not exist yet), and the report then names it. Anything else,
    # or a 2 with nothing named, is the harness breaking.
    if p.returncode not in (0, 1, 2, 5):
        raise Fault(f"{label}: pytest exited {p.returncode}: {(p.stderr or p.stdout).strip().splitlines()[-1:]}")
    out = {"tests": 0, "failed": 0, "errors": [], "code": p.returncode}
    try:
        for case in ET.parse(report).getroot().iter("testcase"):
            out["tests"] += 1
            bad = case.find("failure") if case.find("failure") is not None else case.find("error")
            if bad is not None:
                out["failed"] += 1
                reason = (bad.get("message") or bad.text or "failed").strip().splitlines()[0][:160]
                out["errors"].append((f"{case.get('classname', '')}::{case.get('name', '')}", reason))
    except ET.ParseError:
        raise Fault(f"{label}: pytest wrote no readable report")
    finally:
        report.unlink(missing_ok=True)
    if p.returncode in (1, 2) and not out["failed"]:
        raise Fault(f"{label}: pytest exited {p.returncode} but named no failing test")
    return out


def fast_sample(tree, suite, log, timeout, seed=FAST_SEED, k=FAST_SAMPLE):
    """A fixed, seeded sample of the suite's tests: the same tests every time for the same tree."""
    cmd = [sys.executable, "-m", "pytest", *suite, "--collect-only", "-q", "-p", "no:cacheprovider"]
    p = subprocess.run(cmd, cwd=str(tree), capture_output=True, text=True, timeout=timeout,
                       env={**__import__("os").environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(tree)})
    ids = sorted(line.strip() for line in p.stdout.splitlines() if "::" in line and not line.startswith(" "))
    if p.returncode not in (0, 5):
        with open(log, "a") as f:
            f.write(f"\n===== collect\n{p.stdout}\n{p.stderr}\n")
        raise Fault("suite: could not collect the tests for the fast sample")
    return sorted(random.Random(seed).sample(ids, min(k, len(ids))))


class _Stages(dict):
    """The cascade's stages; tells `on_stage` as each one gets its numbers, so the Swarm page can show it live."""

    def __init__(self, on_stage=None):
        super().__init__()
        self.on_stage = on_stage

    def __setitem__(self, name, info):
        super().__setitem__(name, info)
        if self.on_stage:
            try:
                self.on_stage(name, info)
            except Exception:
                pass


def run(item, repo=None, base=None, branch=None, fast=False, capabilities=("unit",), suite=("tests",),
        log_dir=None, timeout=900, on_stage=None):
    """Run the cascade for one item. Returns
    {verdict, stage, stages: {name: {...}}, errors: [(name, reason)], unavailable: [..], scorecard, log}."""
    repo = Path(repo or ROOT)
    base, branch = base or item.get("base"), branch or item.get("branch")
    log_dir = Path(log_dir or repo / "data" / "swarm" / "logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / f"{item['_id']}-{time.strftime('%Y%m%d-%H%M%S')}-{random.randrange(16**4):04x}.log"
    log.write_text(f"item {item['_id']} base {base} branch {branch} fast={fast}\n")
    res = {"verdict": "pass", "stage": None, "stages": _Stages(on_stage), "errors": [], "unavailable": [],
           "scorecard": "not yet measured", "fast": fast, "log": str(log)}
    tree = None

    def stop(verdict, stage, errors):
        res.update({"verdict": verdict, "stage": stage, "errors": list(errors)})
        with open(log, "a") as f:
            f.write(f"\n{verdict.upper()} at {stage}\n" + "\n".join(f"{n}: {r}" for n, r in errors) + "\n")
        return res

    try:
        if not base or not branch:
            raise Fault("the item has no base commit or branch to check")
        changed = changed_files(repo, base, branch)
        emap = trusted_map(repo, base)
        out_of_scope = scope(item, changed, emap)
        res["stages"]["scope"] = {"files": len(changed), "failed": len(out_of_scope)}
        if out_of_scope:
            return stop("fail", "scope", [("scope", e) for e in out_of_scope])
        tree = build_tree(repo, base, branch, item, changed)

        acc = item["acceptance"]
        if acc["environment"] not in capabilities:
            res["unavailable"].append(f"acceptance:{acc['environment']}")
            res["stages"]["acceptance"] = {"unavailable": acc["environment"]}
        else:
            r = _pytest(tree, [acc["test"]], log, "acceptance", timeout)
            res["stages"]["acceptance"] = {"tests": r["tests"], "failed": r["failed"]}
            if r["code"] == 5 or r["tests"] == 0:
                return stop("fail", "acceptance", [(acc["test"], "the acceptance test collected no tests")])
            if r["failed"]:
                return stop("fail", "acceptance", r["errors"])

        own = [t for t in emap.get(item["element"], {}).get("tests", []) if (tree / t).exists()]
        if own:
            r = _pytest(tree, own, log, "element", timeout)
            res["stages"]["element"] = {"tests": r["tests"], "failed": r["failed"]}
            if r["failed"]:
                return stop("fail", "element", r["errors"])
        else:
            res["stages"]["element"] = {"tests": 0, "failed": 0}

        targets = [s for s in suite if (tree / s).exists()]
        if fast and targets:
            targets = fast_sample(tree, targets, log, timeout)
        if targets:
            r = _pytest(tree, targets, log, "suite", timeout)
            res["stages"]["suite"] = {"tests": r["tests"], "failed": r["failed"]}
            if r["failed"]:
                return stop("fail", "suite", r["errors"])
        res["stages"]["scorecard"] = {"note": res["scorecard"]}
        if res["unavailable"]:
            return stop("fault", "acceptance", [("environment_unavailable", f"{u.split(':')[1]} is needed to run "
                                                 f"the acceptance test; it was not run") for u in res["unavailable"]])
        return res
    except Fault as e:
        return stop("fault", res["stage"] or "harness", [("harness", str(e))])
    except Exception as e:                    # a crash in the cascade is the cascade's fault, not the item's
        return stop("fault", "harness", [("harness", f"{type(e).__name__}: {e}")])
    finally:
        if tree is not None:
            drop_tree(repo, tree)


def acceptance_at(item, commit, repo=None, capabilities=("unit",), log_dir=None, timeout=900):
    """Run only the item's acceptance test against one commit as it stands.
    Returns {"ran": bool, "passed": bool, "errors": [(name, reason)], "why": str}. Used twice: before a test is
    frozen (it must fail while the feature does not exist) and after a merge (it must pass on the target)."""
    repo = Path(repo or ROOT)
    acc = item["acceptance"]
    if acc["environment"] not in capabilities:
        return {"ran": False, "passed": False, "errors": [], "why": f"needs {acc['environment']}, not available here"}
    log_dir = Path(log_dir or repo / "data" / "swarm" / "logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / f"{item['_id']}-acceptance-{time.strftime('%Y%m%d-%H%M%S')}-{random.randrange(16**4):04x}.log"
    tree = None
    try:
        tree = build_tree(repo, commit, commit, item, [])
        r = _pytest(tree, [acc["test"]], log, "acceptance", timeout)
        return {"ran": True, "passed": r["tests"] > 0 and not r["failed"], "errors": r["errors"],
                "why": "collected no tests" if r["tests"] == 0 else "", "log": str(log)}
    except Fault as e:
        return {"ran": False, "passed": False, "errors": [], "why": str(e), "log": str(log)}
    finally:
        if tree is not None:
            drop_tree(repo, tree)


def render(res):
    """What an agent reads: at most 15 lines. First line the verdict with counts, one ERROR line per
    failure, the log path last. Everything else is in the log."""
    tests = sum(s.get("tests", 0) for s in res["stages"].values())
    failed = len(res["errors"])
    head = {"pass": f"PASS {tests} tests in {len(res['stages'])} stages",
            "fail": f"FAIL at {res['stage']}: {failed} failed, {tests} tests run",
            "fault": f"FAULT at {res['stage']}: the check could not be completed; this does not count against the item"
            }[res["verdict"]]
    lines = [head + (" (fast sample)" if res.get("fast") else "")]
    tail = [f"scorecard: {res['scorecard']}", f"log: {res['log']}"]
    room = MAX_LINES - len(lines) - len(tail)
    shown = res["errors"] if failed <= room else res["errors"][:room - 1]
    lines += [f"ERROR {name}: {' '.join(str(reason).split())[:200]}" for name, reason in shown]
    if failed > len(shown):
        lines.append(f"ERROR and {failed - len(shown)} more; see the log")
    return "\n".join(lines + tail)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Run the check cascade for one work item.")
    ap.add_argument("--item", required=True)
    ap.add_argument("--fast", action="store_true", help="run a fixed, seeded sample of the suite")
    ap.add_argument("--can", default="unit", help="comma-separated environments available here: unit,mac,live,bench")
    a = ap.parse_args(argv)
    import forge
    item = forge.connect().work_items.find_one({"_id": a.item})
    if not item:
        sys.exit(f"no work item {a.item}")
    res = run(item, fast=a.fast, capabilities=tuple(a.can.split(",")))
    print(render(res))
    sys.exit({"pass": 0, "fail": 1, "fault": 2}[res["verdict"]])


if __name__ == "__main__":
    main()
