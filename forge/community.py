"""Community projects: what a maker must show before their gadget is listed for others, and the list itself.

A listed project is one someone built. The check is code and counts what is there; it cannot watch a video, so
what the pictures show is vouched for by the maker and, later, by others who build it.

The list lives in this installation's database. There is no shared server yet: see docs/create-flow.md.
"""
import re

from bson import ObjectId

from . import ledger

PHOTO, VIDEO = (".jpg", ".jpeg", ".png", ".webp", ".heic"), (".mp4", ".mov", ".m4v")
NEED_PHOTOS, NEED_VIDEOS = 3, 1
MAX_FILE = 100 * 1024 * 1024        # a 10 second phone video, even in 4K, is well under this
LEVELS = ((12, "Simple"), (28, "Moderate"), (10 ** 9, "Involved"))


def kind_of(name):
    n = name.lower()
    return "photo" if n.endswith(PHOTO) else "video" if n.endswith(VIDEO) else None


def safe_name(name):
    n = re.sub(r"[^A-Za-z0-9._-]+", "-", name.rsplit("/", 1)[-1]).strip("-.")[:80]
    if not n or not kind_of(n):
        raise ValueError("Add a photo (JPG, PNG, WebP, HEIC) or a video (MP4 or MOV).")
    return n


def complexity(parts, wires, printed):
    """How much there is to put together, from counts: every part placed, wire run and piece printed is one step."""
    steps = parts + wires + printed
    return {"steps": steps, "level": next(name for top, name in LEVELS if steps <= top)}


def checklist(card):
    """The requirements for listing, each with whether this project meets it. `card` is views.card()'s result."""
    proof = card.get("proof") or []
    photos, videos = sum(p["kind"] == "photo" for p in proof), sum(p["kind"] == "video" for p in proof)
    r = card.get("readings") or {"done": 0, "of": 0}
    return [
        {"id": "verified", "ok": bool(card.get("verified")), "need": "The design is on main with every check passed",
         "have": "verified" if card.get("verified") else ("a check is stale: re-run it" if card.get("stale") else "not finished yet")},
        {"id": "built", "ok": bool(card.get("built")), "need": "You built one complete prototype of exactly this design",
         "have": "you said so" if card.get("built") else "not confirmed"},
        {"id": "video", "ok": videos >= NEED_VIDEOS, "need": "A video of it working, 10 seconds or less",
         "have": f"{videos} video{'s' if videos != 1 else ''}"},
        {"id": "photos", "ok": photos >= NEED_PHOTOS, "need": f"{NEED_PHOTOS} photos: the whole thing, the wiring inside, and it in use",
         "have": f"{photos} of {NEED_PHOTOS}"},
        {"id": "readings", "ok": bool(card.get("verified")) and r["done"] >= r["of"], "need": "Every meter reading from the Test steps filled in",
         "have": f"{r['done']} of {r['of']}" if r["of"] else ("no test steps in this design" if card.get("verified") else "not designed yet")},
    ]


def submit(db, user, card, name=None):
    """List the user's project if it meets every requirement. Returns {listed, missing}."""
    missing = [c for c in checklist(card) if not c["ok"]]
    if missing:
        return {"listed": False, "missing": missing}
    doc = {"userId": user, "slug": card["slug"], "by": name or user, "title": card["title"], "brief": card.get("brief") or "", "blurb": card.get("blurb") or "",
           "cost": card.get("cost"), "complexity": card.get("complexity"), "pictures": card.get("pictures") or [],
           "proof": card.get("proof") or [], "jobId": card.get("jobId"), "ts": ledger.now()}
    db.community.update_one({"userId": user, "slug": card["slug"]}, {"$set": doc, "$setOnInsert": {"stars": []}}, upsert=True)
    return {"listed": True, "missing": []}


def _out(d, user):
    return {"id": str(d["_id"]), "slug": d["slug"], "owner": d["userId"], "by": "you" if d["userId"] == user else d.get("by") or d["userId"],
            "title": d["title"], "brief": d.get("brief") or "", "blurb": d.get("blurb") or "", "cost": d.get("cost"), "complexity": d.get("complexity"),
            "pictures": d.get("pictures") or [], "proof": d.get("proof") or [], "stars": len(d.get("stars") or []),
            "starred": user in (d.get("stars") or []), "community": True}


def search(db, user, q=""):
    words = [w for w in re.findall(r"[a-z0-9]+", (q or "").lower()) if len(w) > 1]
    out = []
    for d in db.community.find({}).sort("ts", -1):
        text = f"{d['title']} {d.get('blurb') or ''} {d.get('by') or ''}".lower()
        if all(w in text for w in words):
            out.append(_out(d, user))
    return sorted(out, key=lambda e: -e["stars"])[:60]


def starred(db, user):
    return [_out(d, user) for d in db.community.find({"stars": user}).sort("ts", -1)]


def star(db, user, entry_id, on=True):
    try:
        oid = ObjectId(str(entry_id))
    except Exception:
        return None
    db.community.update_one({"_id": oid}, {"$addToSet" if on else "$pull": {"stars": user}})
    d = db.community.find_one({"_id": oid})
    return _out(d, user) if d else None
