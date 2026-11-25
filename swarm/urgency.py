"""Urgency: how much rides on a change if it is wrong. Code assigns it from facts about the change.

    low  -> the swarm applies it without asking
    high -> it is put to the director (Nikhil), with the reasons below

classify() takes the files touched, each file's diff, the cascade's result and the item's history. It
never takes an agent's opinion: there is no argument through which an agent can say "this is safe".
When the classifier cannot inspect something (a binary file, a diff it cannot read), that is high.

Changing this file is itself high urgency, as is changing anything else in POWERS.
"""
import re
import subprocess
from pathlib import Path

from . import elements

ROOT = Path(__file__).resolve().parent.parent

# What decides what the swarm may do without asking.
POWERS = ("swarm/urgency.py", "swarm/checks.py", "swarm/queue.py", "swarm/elements.yaml", "swarm/elements.py",
          "swarm/models.yaml", "swarm/decisions.yaml", "swarm/plan/**", "swarm/profiles.yaml", "swarm/supervisor.py",
          "swarm/secrets.py", "swarm/tools.py", "swarm/apply.py", "swarm/gate.py", "swarm/director.py", "swarm/views.py", "swarm/agents/*/brief.md", "forge/runner.py", "plugin/**/.mcp.json",
          "plugin/**/server-launch.sh", ".claude/**")
# Code whose removal a git revert of the swarm's commit would restore, but which a person asked to keep.
KEEP = ("forge/tray.py", "forge/cover.py", "scripts/build_trays.py", "library/trays/**")
USER_DATA = ("ideas-repo/**", "data/**", ".env", ".env.*", ".mongodb/**")
INSTALLS = ("requirements.txt", "requirements-*.txt", "pyproject.toml", "setup.py", "sim/package.json",
            "sim/package-lock.json", "**/package.json", "**/package-lock.json", "start.command")
RULER = ("evaluation/**", "tests/acceptance/**", "scorecard/**", "**/scorecard*", "**/noise_bands*")
MIGRATIONS = ("forge/migrations.py",)
TEXT_ONLY = (".md", ".txt", ".rst")
# Page markup, styles and page scripts hold no check: `max-width: 40rem` is not a limit and a "Power & pins"
# tab label is not power logic. The limit and safety rules skip these files; every other rule still applies.
PRESENTATION = ("api/static/**/*.html", "api/static/**/*.css", "api/static/**/*.js", "api/static/*.html",
                "api/static/*.css", "api/static/*.js")

TEST_FILE = re.compile(r"(^|/)(tests?/.*|test_[^/]*\.py|[^/]*_test\.py|conftest\.py)$")
ASSERTION = re.compile(r"^\s*(assert\b|raise\b|self\.assert|pytest\.raises|expect\()")
SKIP = re.compile(r"pytest\.mark\.(skip|skipif|xfail)|pytest\.skip\(|unittest\.skip|\.skip\(|\bxfail\b|--deselect|"
                  r"--ignore|collect_ignore|-k ['\"]not ")
THRESHOLD = re.compile(r"(?i)\b(thresholds?|tol(erance)?|min_[a-z_]+|max_[a-z_]+|[a-z_]*_(min|max|limit|tol)|limit|margin|derat\w*)\b")
NUMBER = re.compile(r"-?\d+(\.\d+)?")
SAFETY = re.compile(r"(?i)(\bcurrent|_current|\bamps?\b|\bma\b|_ma\b|fuse|\bthermal|junction|temperature|"
                    r"\btemp_|_temp\b|overcurrent|over_current|protection|protect_|short[_ ]circuit|\bshorts?\b|"
                    r"\bvoltage|_voltage|_v_max|\bpower|_power|\bwatts?\b|_w\b|battery|\bvin\b|reverse[_ ]polarity)")
DESTRUCTIVE = re.compile(r"(?i)(\.drop\(|drop_collection|drop_database|drop_index|delete_many|delete_one|\$unset|"
                         r"\$rename|\.rename\(|update_many|replace_one|\.remove\(|rmtree|unlink\()")
OUTSIDE = re.compile(r"(?i)(pip3? install|uv pip|npm (install|i)\b|brew install|apt(-get)? install|curl |wget |"
                     r"git push|['\"]push['\"]|--force|sudo |subprocess\.[a-z_]+\(\s*\[?\s*['\"](pip|npm|brew|curl|wget|sudo)|"
                     r"gh (pr|release|repo)|twine upload|publish)")
URL = re.compile(r"https?://([A-Za-z0-9.\-]+)")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "example.com", "www.w3.org"}
IDEAS = re.compile(r"(merge_to_main\(|session\.merge\(|forge_merge|\.jobs\.(delete|update|replace|drop)|"
                   r"\.messages\.(delete|drop)|ideas-repo)")
SECRETS = re.compile(r"(?i)(\.env\b|hf_token|api[_-]?key|auth[_-]?token|secret|password|ANTHROPIC_[A-Z_]+)")

MAX_FAILURES = 5
BRAKE_RATE = 0.05
BRAKE_MIN_APPLIED = 20      # below this, one revert is already over 5 %, so the small-sample rule is two reverts


def _match(path, patterns):
    return any(elements._regex(p).match(path) for p in patterns)


def _lines(diff):
    """(added, removed) content lines of a unified diff, without the headers."""
    added, removed = [], []
    for line in (diff or "").splitlines():
        if line.startswith(("+++", "---", "@@", "diff ", "index ")):
            continue
        if line.startswith("+"):
            added.append(line[1:])
        elif line.startswith("-"):
            removed.append(line[1:])
    return added, removed


def _threshold_changes(added, removed):
    """Config or code lines that name a limit and whose numbers differ between the two sides."""
    def limits(lines):
        return {re.sub(r"\s+", " ", ln.strip()) for ln in lines if THRESHOLD.search(ln) and NUMBER.search(ln)}
    return sorted(limits(added) ^ limits(removed))


def classify(files, element, check, failures=0, braked=(), emap=None):
    """files: [{"path", "status": A|M|D, "diff": unified diff text or None when it could not be read}].
    check: the cascade's result (swarm/checks.run). Returns {"urgency": "low"|"high", "reasons": [...]}."""
    reasons = []

    def high(why):
        if why not in reasons:
            reasons.append(why)

    if not check or check.get("verdict") != "pass":
        high(f"the check cascade did not pass ({(check or {}).get('verdict', 'not run')})")
    for u in (check or {}).get("unavailable", []):
        high(f"not fully verified: {u.replace(':', ' needs ')}, which is not available here")
    if (check or {}).get("fast"):
        high("only the fast sample of the suite was run")
    if failures >= MAX_FAILURES:
        high(f"this item has failed {failures} times")
    if element in braked:
        high(f"{element} is over its revert limit; every change to it is ask-first until the director resets it")
    if not files:
        high("no files were given to classify")

    for f in files:
        path, status, diff = f["path"], f.get("status", "M"), f.get("diff")
        added, removed = _lines(diff)
        doc = path.endswith(TEXT_ONLY) and not _match(path, POWERS)
        if _match(path, POWERS):
            high(f"{path}: changes what the swarm may do without asking")
        if _match(path, RULER) or (emap and "evaluation" in elements.owners(path, emap)) or \
                (emap is None and elements.owner(path) == "evaluation"):
            high(f"{path}: touches the ruler (scorecard, evaluation sets, noise bands or a frozen test)")
        if _match(path, USER_DATA):
            high(f"{path}: touches users' ideas, local data or secrets")
        if _match(path, INSTALLS):
            high(f"{path}: changes what gets installed or run on the user's computer")
        if _match(path, KEEP) and status == "D":
            high(f"{path}: removes tray code the director said to keep")
        if status == "D" and not TEST_FILE.search(path) and not _match(path, KEEP):
            pass                              # deleting ordinary code is undone by a revert
        if diff is None:
            high(f"{path}: the change could not be read (binary or too large), so it cannot be judged")
            continue
        if TEST_FILE.search(path):
            if status == "D":
                high(f"{path}: deletes a test")
            elif status == "M" and (removed or any(SKIP.search(ln) for ln in added)):
                high(f"{path}: edits an existing test")
            elif any(SKIP.search(ln) for ln in added):
                high(f"{path}: adds a skipped or expected-to-fail test")
        elif not doc:
            if any(ASSERTION.match(ln) for ln in removed):
                high(f"{path}: removes a check (an assert or raise)")
            if any(SKIP.search(ln) for ln in added):
                high(f"{path}: skips or deselects tests")
            page = _match(path, PRESENTATION)
            changed_limits = [] if page else _threshold_changes(added, removed)
            if changed_limits:
                high(f"{path}: changes a limit or threshold ({changed_limits[0][:60]})")
            if not page and any(SAFETY.search(ln) for ln in added + removed):
                high(f"{path}: touches power, current, thermal or protection logic")
            if any(OUTSIDE.search(ln) for ln in added):
                high(f"{path}: reaches outside the repo (install, publish, push, download)")
            hosts = {h.lower() for ln in added for h in URL.findall(ln)} - \
                    {h.lower() for ln in removed for h in URL.findall(ln)} - LOCAL_HOSTS
            if hosts:
                high(f"{path}: adds an outside service ({sorted(hosts)[0]})")
            if any(IDEAS.search(ln) for ln in added):
                high(f"{path}: adds code that merges, edits or deletes users' ideas")
            if any(SECRETS.search(ln) for ln in added + removed):
                high(f"{path}: touches how secrets are handled")
        if _match(path, MIGRATIONS) and any(DESTRUCTIVE.search(ln) for ln in added):
            high(f"{path}: a migration that drops or rewrites data cannot be undone by a git revert")
    return {"urgency": "high" if reasons else "low", "reasons": reasons}


def facts(repo, base, branch):
    """The files a branch changes, with each file's diff, read from git. None for a diff git calls binary."""
    def git(*args):
        r = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, errors="replace")
        if r.returncode != 0:
            raise RuntimeError(f"git {' '.join(args[:3])}: {r.stderr.strip()[:200]}")
        return r.stdout
    out = []
    for line in git("diff", "--name-status", "--no-renames", base, branch).splitlines():
        status, path = line.split("\t", 1)
        diff = git("diff", "--no-renames", "--unified=0", base, branch, "--", path)
        out.append({"path": path, "status": status[0], "diff": None if "Binary files" in diff or len(diff) > 400_000
                    else diff})
    return out


# -- the revert brake -----------------------------------------------------------------------------------

def record(db, element, applied=0, reverted=0):
    db.swarm_counters.update_one({"_id": element}, {"$inc": {"applied": applied, "reverted": reverted}}, upsert=True)
    doc = db.swarm_counters.find_one({"_id": element})
    if over_limit(doc.get("applied", 0), doc.get("reverted", 0)) and not doc.get("braked"):
        db.swarm_counters.update_one({"_id": element}, {"$set": {"braked": True}})
    return db.swarm_counters.find_one({"_id": element})


def over_limit(applied, reverted):
    if applied >= BRAKE_MIN_APPLIED:
        return reverted / applied > BRAKE_RATE
    return reverted >= 2


def braked(db):
    """Elements whose changes are all ask-first. Only reset() clears one, and only the director calls it."""
    return sorted(d["_id"] for d in db.swarm_counters.find({"braked": True}))


def reset(db, element, who):
    if who != "director":
        raise PermissionError("only the director resets an element's revert brake")
    db.swarm_counters.update_one({"_id": element}, {"$set": {"braked": False, "applied": 0, "reverted": 0}})
