"""Where Gadget Forge keeps its code and where it keeps the user's things.

CODE is the folder this code runs from. In a checkout that is also where everything else lives, as it always has.
In the packaged plugin the launcher installs each version into its own read-only folder and sets GF_HOME, so the
user's database, designs, runs, settings and the downloaded MongoDB stay put across versions:

    GF_HOME/            ~/Library/Application Support/GadgetForge on a Mac
      .env              settings (optional)
      data/             database files, runs, proof media, logs
      ideas-repo/       the designs (a git repository)
      .mongodb/         the MongoDB program, downloaded once
      versions/<v>/     the code of each installed version (the launcher's business)
"""
import os
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent


def home():
    """The user's folder: GF_HOME when the launcher set it, else the checkout itself."""
    h = os.environ.get("GF_HOME", "").strip()
    return Path(h).expanduser() if h else CODE


def data():
    return home() / "data"


def env_file():
    return home() / ".env"


def mongodb():
    return home() / ".mongodb"


def ideas_repo():
    return Path(os.environ.get("IDEAS_REPO") or home() / "ideas-repo").expanduser().resolve()


def packaged():
    return (CODE / "VERSION").exists()


def version():
    """The released version (the VERSION file the release build writes), or 'dev' for a checkout."""
    try:
        return (CODE / "VERSION").read_text().strip() or "dev"
    except OSError:
        return "dev"
