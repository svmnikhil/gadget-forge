"""Apply Gadget Forge's schema to whatever MONGODB_URI points at: `python -m scripts.setup_atlas`.
Only needed for a remote database; the built-in local one migrates itself on every start.
The schema itself lives in forge/migrations.py."""
import forge
from forge import migrations


def main():
    forge.require_config()
    db = forge.connect()
    print("ready:", db.name, "schema v" + str(migrations.ensure(db)), db.list_collection_names())


if __name__ == "__main__":
    main()
