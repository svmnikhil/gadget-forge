"""Designs live in a separate git repo (IDEAS_REPO). main = verified only; one branch per job."""
import os
import subprocess
from pathlib import Path


def repo():
    from . import paths
    return paths.ideas_repo()


def git(*args):
    r = subprocess.run(["git", *args], cwd=repo(), capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip()


def ensure_repo():
    repo().mkdir(parents=True, exist_ok=True)
    if not (repo() / ".git").exists():
        git("init", "-q", "-b", "main")
        git("commit", "-q", "--allow-empty", "-m", "init")


def design_dir(user, slug):
    return repo() / "ideas" / user / slug


def ensure_branch(branch, user, slug, prompt, fresh=False):
    """Create the job branch from main with idea.md as c0. Idempotent on resume. `fresh` starts a new version of an
    existing idea from nothing: its folder is emptied on this branch, so the crew designs it again without seeing
    the last version, which stays in main's history until this one lands."""
    ensure_repo()
    if branch in git("branch", "--list", branch):
        git("checkout", "-q", branch)
        return git("rev-parse", "HEAD")
    git("checkout", "-q", "-b", branch, "main")
    d = design_dir(user, slug)
    if fresh and d.exists():
        import shutil
        shutil.rmtree(d)
        d.mkdir(parents=True)
        (d / "idea.md").write_text(prompt + "\n")
        return commit(f"{slug}: new version, started clean (c0)")
    d.mkdir(parents=True, exist_ok=True)
    idea = d / "idea.md"
    if idea.exists():                      # existing idea: this branch is a requested change to it
        idea.write_text(idea.read_text().rstrip() + f"\n\nChange request: {prompt}\n")
        return commit(f"{slug}: change request (c0)")
    idea.write_text(prompt + "\n")
    return commit(f"{slug}: idea (c0)")


def commit(message, only=None):
    """Commit the design. A gate that passed commits everything its attempt wrote. Anything else (`only`: the files
    or folders that changed, possibly none) commits just those: a failed attempt's files can sit uncommitted in the
    folder, and must not reach the branch as if they had passed."""
    if only is None:
        git("add", "-A")
    elif only:
        git("add", "-A", "--", *[str(p) for p in only])
    git("commit", "-q", "--allow-empty", "-m", message)
    return git("rev-parse", "HEAD")


def merge_to_main(branch):
    git("checkout", "-q", "main")
    git("merge", "-q", "--no-edit", "-X", "theirs", branch)
    return git("rev-parse", "HEAD")
