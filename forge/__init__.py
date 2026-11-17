"""Loads .env from the repo root on import (values in .env win over the shell's)."""
import os
import sys
from pathlib import Path


try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
except ImportError:
    pass


def require_config():
    """Fail early with a plain message instead of a DNS traceback."""
    uri = os.environ.get("MONGODB_URI", "")
    problems = []
    if not uri or "CLUSTER.mongodb.net" in uri or "<" in uri:
        problems.append("MONGODB_URI in .env is missing or still the template value")
    if problems:
        sys.exit("CONFIG ERROR: " + "; ".join(problems) + ". Fix with: open -e .env")


_client = None


def connect():
    """One database handle per process, shared by the MCP tools and the viewer."""
    global _client
    if _client is None:
        uri = os.environ["MONGODB_URI"]
        if uri.startswith("mongomock://"):          # in-memory database for protocol tests
            import mongomock
            _client = mongomock.MongoClient()
        else:
            from pymongo import MongoClient
            _client = MongoClient(uri, serverSelectionTimeoutMS=15000)
    return _client[os.environ.get("MONGODB_DB", "forge")]
