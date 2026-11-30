"""The community website: publishing a project there and searching it from the app.

The site is the maker's to choose (the address) and the key is theirs (made on the site after signing in with
GitHub). Both are kept in this computer's settings; the key is never sent anywhere but that site, and never shown
back in full. What is published: the card's facts, the parts list, the checks as GadgetForge ran them, the proof
photos and video, and the design folder as a zip so anyone can check it again.
"""
import io
import json
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from . import gitops, views

UA = "gadgetforge-app"
TIMEOUT = 60


class SiteError(Exception):
    """Why the community site could not be reached or refused, in words for the maker."""


def settings(db, user):
    c = (db.settings.find_one({"_id": user}) or {}).get("community") or {}
    return {"url": (c.get("url") or "").rstrip("/"), "key": c.get("key") or ""}


def save_settings(db, user, url, key=None):
    url = (url or "").strip().rstrip("/")
    if url and not url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise ValueError("The community site's address starts with https://")
    upd = {"community.url": url}
    if key is not None:
        key = key.strip()
        if key and not key.startswith("gfk_"):
            raise ValueError("That is not a GadgetForge key: it starts with gfk_. Make one on the community site.")
        upd["community.key"] = key
    db.settings.update_one({"_id": user}, {"$set": upd}, upsert=True)
    return public(db, user)


def public(db, user):
    s = settings(db, user)
    return {"url": s["url"], "connected": bool(s["url"] and s["key"]), "key": ("gfk_…" + s["key"][-4:]) if s["key"] else ""}


def _call(base, method, path, body=None, key=None, ctype="application/json"):
    data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
    headers = {"user-agent": UA}
    if data is not None:
        headers["content-type"] = ctype
    if key:
        headers["authorization"] = f"Bearer {key}"
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("detail")
        except Exception:
            detail = None
        raise SiteError(detail or f"The community site answered {e.code}.")
    except (urllib.error.URLError, TimeoutError, OSError):
        raise SiteError("The community site could not be reached. Check its address on the Account page and your connection.")


def search(db, user, q):
    """Listed projects on the site, as home-page cards. None when no site is set."""
    s = settings(db, user)
    if not s["url"]:
        return None
    got = _call(s["url"], "GET", "/api/listings?q=" + urllib.parse.quote(q or ""))
    out = []
    for l in got.get("listings", []):
        media = l.get("media") or []
        out.append({"id": str(l["id"]), "slug": l["slug"], "owner": l["maker"], "by": l["maker"], "title": l["name"], "brief": l.get("brief") or "",
                    "blurb": l.get("blurb") or "", "cost": l.get("cost"), "complexity": {"level": l["complexity"], "steps": l.get("steps") or 0} if l.get("complexity") else None,
                    "pictures": [{"url": f"{s['url']}/media/{m['r2key']}", "what": "built", "kind": m["kind"], **({"seconds": m["seconds"]} if m.get("seconds") else {})}
                                 for m in media],
                    "stars": l.get("stars", 0), "starred": False, "community": True, "site": f"{s['url']}/p/{l['id']}-{l['slug']}"})
    return out


def _design_zip(user, slug):
    """The idea's folder as it is on main, zipped."""
    try:
        files = gitops.git("ls-tree", "-r", "--name-only", "main", "--", f"ideas/{user}/{slug}").splitlines()
    except Exception:
        return None
    if not files:
        return None
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            raw = subprocess_show(f)
            if raw is not None:
                z.writestr(f.split(f"ideas/{user}/{slug}/", 1)[-1], raw)
    return buf.getvalue()


def subprocess_show(path):
    import subprocess
    r = subprocess.run(["git", "show", f"main:{path}"], cwd=gitops.repo(), capture_output=True)
    return r.stdout if r.returncode == 0 else None


def publish(db, user, card, bom, checks, proof_files, version=None):
    """Send a project to the site: its listing, then each proof file, then the design. Returns the site's answer:
    its address and what it still needs before it is shown."""
    s = settings(db, user)
    if not (s["url"] and s["key"]):
        raise SiteError("Connect GadgetForge to the community site first: Account, Community.")
    body = {"slug": card["slug"], "name": card["title"], "brief": card.get("brief"), "blurb": card.get("blurb"), "cost": card.get("cost"),
            "complexity": (card.get("complexity") or {}).get("level"), "steps": (card.get("complexity") or {}).get("steps"),
            "built": card.get("built"), "readings": card.get("readings") or {}, "checks": checks, "parts": bom,
            "design_sha": card.get("designSha"), "app_version": version}
    got = _call(s["url"], "PUT", "/api/listings", body, s["key"])
    lid = got["id"]
    for name, kind, path in proof_files:
        ctype = {"video": "video/mp4" if name.lower().endswith((".mp4", ".m4v")) else "video/quicktime"}.get(kind, "image/jpeg")
        got = _call(s["url"], "PUT", f"/api/listings/{lid}/media/{urllib.parse.quote(name)}", path.read_bytes(), s["key"], ctype)
    z = _design_zip(user, card["slug"])
    if z:
        _call(s["url"], "PUT", f"/api/listings/{lid}/design", z, s["key"], "application/zip")
    final = _call(s["url"], "GET", f"/api/listings/{lid}", None, s["key"])
    return {"id": lid, "url": f"{s['url']}/p/{lid}-{card['slug']}", "status": final["status"], "missing": final["missing"]}


def checks_of(job):
    """The checks GadgetForge ran, as the site shows them: every gate's checks, by title."""
    out = []
    for rel in ("phase-5/checks.json", "phase-5/firmware/checks.json", "phase-6/checks.json"):
        raw = views._branch_file(job, rel)
        try:
            c = json.loads(raw) if raw else {}
        except ValueError:
            continue
        out += [{"name": x.get("title") or x.get("id"), "ok": bool(x.get("ok"))} for x in c.get("checks", [])]
    return out
