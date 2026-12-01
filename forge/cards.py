"""The card a project shows on the home page: its name, pictures of the design and of the built thing, one line
about it, what it costs and how much there is to put together. Everything on a card is read from committed,
gate-verified files or from what the maker uploaded; a value nobody knows is None, never a guess."""
import json
import os
import shutil
from pathlib import Path

from bson import ObjectId

from . import community, ledger, media, views

ROOT = Path(__file__).resolve().parent.parent


def data_dir():
    from . import paths
    return Path(os.environ.get("GF_DATA_DIR") or paths.data())


def proof_dir(user, slug):
    return data_dir() / "proof" / user / slug


def proof(db, user, slug):
    return [{"name": p["name"], "kind": p["kind"], "url": f"/proof/{user}/{slug}/{p['name']}", **({"seconds": p["seconds"]} if p.get("seconds") else {})}
            for p in db.proof.find({"userId": user, "slug": slug}).sort("ts", 1)]


def add_proof(db, user, slug, name, src):
    """Keep an uploaded photo or video of the built gadget. `src` is the uploaded file. A project has one video,
    at most 10 seconds long."""
    name = community.safe_name(name)
    kind = community.kind_of(name)
    size = Path(src).stat().st_size
    if not size:
        raise ValueError("That file is empty.")
    if size > community.MAX_FILE:
        raise ValueError("That file is over 100 MB.")
    extra = {}
    if kind == "video":
        other = db.proof.find_one({"userId": user, "slug": slug, "kind": "video", "name": {"$ne": name}})
        if other:
            raise ValueError("This project already has its video. Remove it to add a different one.")
        secs = media.video_seconds(src)
        if secs is None:
            raise ValueError("The video's length could not be read. Record it with your phone's camera as MP4 or MOV and add it again.")
        if media.too_long(secs):
            raise ValueError(f"That video is {round(secs)} seconds. Keep it to {int(media.MAX_VIDEO_S)} seconds or less: trim it and add it again.")
        extra["seconds"] = secs
    d = proof_dir(user, slug)
    d.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, d / name)
    db.proof.update_one({"userId": user, "slug": slug, "name": name},
                        {"$set": {"kind": kind, "bytes": size, "ts": ledger.now(), **extra}}, upsert=True)
    return {"name": name, "kind": kind, **extra}


def remove_proof(db, user, slug, name):
    f = proof_dir(user, slug) / community.safe_name(name)
    db.proof.delete_one({"userId": user, "slug": slug, "name": f.name})
    if f.exists():
        f.unlink()


def set_built(db, user, slug, built):
    db.built.update_one({"_id": f"{user}:{slug}"}, {"$set": {"built": bool(built), "ts": ledger.now()}}, upsert=True)


def _json(job, rel):
    raw = views._branch_file(job, rel)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def card(db, user, e, catalogue=None):
    """One overview entry (views.overview) as a home-page card."""
    jid = (e.get("main") or {}).get("jobId") or (e.get("pending") or {}).get("jobId")
    job = db.jobs.find_one({"_id": ObjectId(jid)}) if jid else \
        db.jobs.find_one({"createdBy": user, "ideaSlug": e["slug"]}, sort=[("createdAt", -1)])
    out = {"slug": e["slug"], "owner": user, "by": "you", "title": e.get("name") or views.short_name(e["title"]), "brief": e["title"], "jobId": str(job["_id"]) if job else None,
           "blurb": None, "cost": None, "complexity": None, "pictures": [], "community": False,
           "verified": bool(e.get("onMain") and e.get("main") and not e["main"].get("stale")), "stale": bool((e.get("main") or {}).get("stale")),
           "status": "working" if e.get("pending") else "stalled" if e.get("stalled") else "done" if e.get("onMain") else "started",
           "waiting": (e.get("pending") or {}).get("status") in ("awaiting_merge", "awaiting_choices"),
           "waitingFor": (e.get("pending") or {}).get("status") if (e.get("pending") or {}).get("status") in ("awaiting_merge", "awaiting_choices") else None,
           "proof": proof(db, user, e["slug"]), "built": bool((db.built.find_one({"_id": f"{user}:{e['slug']}"}) or {}).get("built")),
           "readings": {"done": 0, "of": 0}, "updated": e.get("updated"), "version": e.get("version")}
    if not job:
        return out
    spec, conn, body = _json(job, "phase-1/goalspec.json"), _json(job, "phase-5/connections.json"), _json(job, "phase-6/body.json")
    out["blurb"] = (spec or {}).get("intent")
    if ((spec or {}).get("name") or "").strip() and not e.get("name"):
        out["title"] = spec["name"].strip()[:views.NAME_MAX]
    bom = _json(job, "phase-5/bom.json")
    if bom is not None and catalogue is not None:
        known = [catalogue.get(x.get("partId"), {}).get("unitCost1") for x in bom]      # the same lines the Parts drawer totals
        if all(k is not None for k in known):
            out["cost"] = round(sum(k * x.get("qty", 1) for k, x in zip(known, bom)), 2)
    if conn:
        out["complexity"] = community.complexity(len(conn.get("parts", [])), len(conn.get("wires", [])), len((body or {}).get("pieces", [])))
        steps = conn.get("bringup") or []
        got = job.get("bringup_measured") or {}
        out["readings"] = {"done": sum(1 for i in range(len(steps)) if str((got.get(str(i)) or {}).get("value") or "").strip()), "of": len(steps)}
    body_passed = any(g["gateId"] == "body_bench" and g["status"] == "verified" for g in job.get("gates", []))
    if body and body_passed and views._branch_file(job, "phase-6/body.png"):          # a failed attempt is never the design
        out["pictures"].append({"url": f"/jobs/{job['_id']}/body/body.png", "what": "design", "kind": "photo"})
    for s in ((_json(job, "phase-5/firmware/checks.json") or {}).get("screens") or [])[:3]:
        out["pictures"].append({"url": f"/jobs/{job['_id']}/screens/{s['file']}", "what": "design", "kind": "photo"})
    built = sorted(out["proof"], key=lambda p: p["kind"] != "video")
    out["pictures"] = [{"url": p["url"], "what": "built", "kind": p["kind"], **({"seconds": p["seconds"]} if p.get("seconds") else {})}
                       for p in built] + out["pictures"]
    return out


CREW_USER = "test-user"          # the crew's own forges are projects like any other: they sit in the same list


def home(db, user, catalogue=None, active_slugs=()):
    """The user's projects and the crew's own forges, newest first, then the community projects the user starred."""
    mine = [card(db, user, e, catalogue) for e in views.overview(db, user, active_slugs=active_slugs)]
    if user != CREW_USER:
        mine += [{**card(db, CREW_USER, e, catalogue), "by": "the crew"} for e in views.overview(db, CREW_USER)]
    mine.sort(key=lambda c: str(c.get("updated") or ""), reverse=True)
    own = {(c["owner"], c["slug"]) for c in mine}
    return mine + [c for c in community.starred(db, user) if (c["owner"], c["slug"]) not in own]
