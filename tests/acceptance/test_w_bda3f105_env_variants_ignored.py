"""W-bda3f105: git ignores every variant of the .env file, but not .env.example."""
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _git(*args):
    # the user's global excludes file must not decide the answer: only the repo's .gitignore counts
    return subprocess.run(
        ["git", "-c", "core.excludesFile=/dev/null", *args],
        cwd=REPO, capture_output=True, text=True,
    )


def _deciding_rule(path):
    """(source file, pattern) of the rule that decides `path`, or None when no rule matches.
    --no-index so a tracked file is judged by the patterns alone."""
    out = _git("check-ignore", "-v", "--no-index", path).stdout.strip()
    if not out:
        return None
    rule, _, _ = out.partition("\t")
    source, _, rest = rule.partition(":")
    _, _, pattern = rest.partition(":")
    return source, pattern


@pytest.mark.parametrize("name", [".env", ".env.bak", ".env.local", ".env.old", ".env.backup", ".env.anything"])
def test_env_variant_is_ignored_by_the_repo_gitignore(name):
    rule = _deciding_rule(name)
    assert rule is not None, f"{name} is not ignored"
    source, pattern = rule
    assert not pattern.startswith("!"), f"{name} is un-ignored by {pattern!r}"
    assert source == ".gitignore", f"{name} is ignored by {source}, not the repo's .gitignore"


def test_env_example_is_not_ignored():
    rule = _deciding_rule(".env.example")
    assert rule is None or rule[1].startswith("!"), f".env.example is ignored by {rule}"


def test_env_example_is_still_tracked():
    assert (REPO / ".env.example").is_file()
    assert _git("ls-files", "--", ".env.example").stdout.split() == [".env.example"]
