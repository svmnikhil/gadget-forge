"""Configuration: loads .env from the repo root on import (values in .env win over the shell's).

With no MONGODB_URI set, Gadget Forge runs its own local MongoDB (forge/localdb.py): no account,
no network. Point MONGODB_URI at Atlas or any MongoDB to opt in to a shared database instead.
"""
import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent

try:
    from dotenv import load_dotenv
    if not (_ROOT / ".env").exists() and (_ROOT / ".env.example").exists():
        (_ROOT / ".env").write_text((_ROOT / ".env.example").read_text())
    load_dotenv(_ROOT / ".env", override=True)
except ImportError:
    pass


from .toolchain import extend_path as _extend_path
_extend_path()   # the desktop app's short PATH hides Homebrew tools


def db_uri():
    uri = os.environ.get("MONGODB_URI", "").strip()
    if not uri:
        from . import localdb
        return localdb.URI
    return uri


def require_config():
    """Fail early with a plain message instead of a DNS traceback."""
    uri = os.environ.get("MONGODB_URI", "")
    if uri and ("CLUSTER.mongodb.net" in uri or "<" in uri):
        sys.exit("CONFIG ERROR: MONGODB_URI in .env is still the template value. Fix it with: open -e .env "
                 "(or delete the line entirely to use the built-in local database)")


_client = None
_migrated = False


def connect():
    """One database handle per process. Starts the local server and applies pending migrations as needed."""
    global _client, _migrated
    if _client is None:
        uri = db_uri()
        if uri.startswith("mongomock://"):          # in-memory database for protocol tests
            import mongomock
            _client = mongomock.MongoClient()
            _migrated = True
        else:
            from . import localdb
            if localdb.is_local(uri):
                localdb.ensure_running()
            from pymongo import MongoClient
            try:                                  # the Swarm page's footer shows the driver's own commands
                from swarm import events as _events
                listeners = [_events.listener()]
            except Exception:
                listeners = []
            _client = MongoClient(uri, serverSelectionTimeoutMS=15000, event_listeners=listeners)
    db = _client[os.environ.get("MONGODB_DB", "forge")]
    if not _migrated:
        from . import migrations
        migrations.ensure(db)
        _migrated = True
    return db
