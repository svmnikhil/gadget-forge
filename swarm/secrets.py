"""The secrets store: the Hugging Face token, kept for the server process and nobody else.

    save(token)  -> keeps it as one line, HF_TOKEN=<token>, in the repo's .env
    clear()      -> takes that line out
    get()        -> the token, or None; for the server's own calls to Hugging Face
    status()     -> {"set": True or False}; all that anyone else is ever told

The .env is ignored by git and no swarm worktree holds it. Every other line in it is left as it was, in
order. The file is owner-only (0600) after save and after clear. Nothing here prints or logs, and no error
message repeats a token.

Changing this file is high urgency (swarm/urgency.py, POWERS).
"""
import os
import tempfile
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / ".env"

KEY = "HF_TOKEN"
MODE = 0o600


def _path(path):
    return Path(DEFAULT_PATH if path is None else path)


def _lines(path):
    """The file's lines with their own line endings, or [] when there is no file."""
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            return fh.read().splitlines(keepends=True)
    except FileNotFoundError:
        return []


def _is_ours(line):
    return line.startswith(KEY + "=")


def _value(line):
    value = line[len(KEY) + 1:].strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value


def _write(path, lines):
    """Replace the file in one step with an owner-only one, so it is never half written or briefly open."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write("".join(lines))
        os.chmod(tmp, MODE)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def save(token, path=None):
    """Keep the token. An empty one, or one with any whitespace in it, is refused and nothing changes."""
    if not isinstance(token, str) or not token:
        raise ValueError("the token is empty")
    if any(ch.isspace() for ch in token):
        raise ValueError("the token has a space or a line break in it")
    path = _path(path)
    ours = f"{KEY}={token}\n"
    out, placed = [], False
    for line in _lines(path):
        if not _is_ours(line):
            out.append(line)
        elif not placed:
            out.append(ours)
            placed = True
    if not placed:
        if out and not out[-1].endswith(("\n", "\r")):
            out[-1] += "\n"
        out.append(ours)
    _write(path, out)


def clear(path=None):
    """Take the token out. Nothing to clear is not an error, and a file that is not there is not made."""
    path = _path(path)
    lines = _lines(path)
    kept = [line for line in lines if not _is_ours(line)]
    if kept != lines:
        _write(path, kept)
    elif path.exists():
        os.chmod(path, MODE)


def get(path=None):
    """The token, or None when none is set. For the server process's own use."""
    found = None
    for line in _lines(_path(path)):
        if _is_ours(line):
            found = _value(line) or None
    return found


def status(path=None):
    """Whether a token is set, and nothing of the token: safe to send to the page or to an agent."""
    return {"set": get(path) is not None}
