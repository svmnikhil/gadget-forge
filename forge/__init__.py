"""Loads .env from the repo root on import (values in .env win over the shell's)."""
import os
import sys
from pathlib import Path

# LangGraph checkpoints expire after this long; the ledger and git keep the permanent record.
CHECKPOINT_TTL_S = int(os.environ.get("CHECKPOINT_TTL_DAYS", "30")) * 86400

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
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("OPENAI_API_KEY")):
        problems.append("no model key in .env (ANTHROPIC_API_KEY or OPENAI_API_KEY)")
    if problems:
        sys.exit("CONFIG ERROR: " + "; ".join(problems) + ". Fix with: open -e .env")
