"""Publishing to the community website and searching it, against a stand-in for the site."""
import pytest

from forge import community_site as site
from test_flow import env  # noqa: F401


def test_the_key_is_kept_here_and_never_shown_back(env):
    db = env
    with pytest.raises(ValueError, match="https://"):
        site.save_settings(db, "nikhil", "ftp://example.com", "gfk_x")
    with pytest.raises(ValueError, match="starts with gfk_"):
        site.save_settings(db, "nikhil", "https://forge.example", "sk-not-ours")
    out = site.save_settings(db, "nikhil", "https://forge.example/", "gfk_abcdefgh1234")
    assert out == {"url": "https://forge.example", "connected": True, "key": "gfk_…1234"}
    assert site.save_settings(db, "nikhil", "https://forge.example")["connected"]           # changing the address keeps the key


def test_search_turns_the_sites_listings_into_cards(env, monkeypatch):
    db = env
    assert site.search(db, "nikhil", "pong") is None                                    # no site: the app searches its own list
    site.save_settings(db, "nikhil", "https://forge.example", "gfk_k")
    seen = []
    monkeypatch.setattr(site, "_call", lambda base, m, path, *a, **k: seen.append(path) or {"listings": [
        {"id": 2, "slug": "pocket-pong", "maker": "ana", "name": "Pocket Pong", "blurb": "Two buttons", "cost": 14.85, "complexity": "Moderate", "stars": 3,
         "media": [{"kind": "video", "seconds": 8, "r2key": "l/2/a-clip.mov"}, {"kind": "photo", "r2key": "l/2/b.jpg"}]}]})
    c = site.search(db, "nikhil", "pocket pong")[0]
    assert seen == ["/api/listings?q=pocket%20pong"]
    assert c["site"] == "https://forge.example/p/2-pocket-pong" and c["community"] and c["stars"] == 3
    assert c["pictures"][0] == {"url": "https://forge.example/media/l/2/a-clip.mov", "what": "built", "kind": "video", "seconds": 8}


def test_publishing_sends_the_listing_the_proof_and_the_design(env, monkeypatch, tmp_path):
    db = env
    with pytest.raises(site.SiteError, match="Connect GadgetForge"):
        site.publish(db, "nikhil", {"slug": "x", "title": "X"}, [], [], [])
    site.save_settings(db, "nikhil", "https://forge.example", "gfk_k")
    calls = []

    def fake(base, method, path, body=None, key=None, ctype="application/json"):
        calls.append((method, path, ctype, key))
        if path == "/api/listings":
            assert body["name"] == "Desk light" and body["checks"] == [{"name": "wired", "ok": True}] and body["parts"][0]["name"] == "Nano"
            return {"id": 7}
        if path.endswith("/7"):
            return {"status": "listed", "missing": []}
        return {}
    monkeypatch.setattr(site, "_call", fake)
    monkeypatch.setattr(site, "_design_zip", lambda user, slug: b"PK\x03\x04zip")
    (tmp_path / "working.mp4").write_bytes(b"v")
    (tmp_path / "whole.jpg").write_bytes(b"p")
    card = {"slug": "desk-light", "title": "Desk light", "built": True, "readings": {"done": 3, "of": 3}}
    got = site.publish(db, "nikhil", card, [{"name": "Nano", "qty": 1, "cost": 24.95}], [{"name": "wired", "ok": True}],
                       [("working.mp4", "video", tmp_path / "working.mp4"), ("whole.jpg", "photo", tmp_path / "whole.jpg")], "0.1.0")
    assert got == {"id": 7, "url": "https://forge.example/p/7-desk-light", "status": "listed", "missing": []}
    assert [(m, p, c) for m, p, c, _k in calls] == [("PUT", "/api/listings", "application/json"), ("PUT", "/api/listings/7/media/working.mp4", "video/mp4"),
                                                   ("PUT", "/api/listings/7/media/whole.jpg", "image/jpeg"), ("PUT", "/api/listings/7/design", "application/zip"),
                                                   ("GET", "/api/listings/7", "application/json")]
    assert all(k == "gfk_k" for *_x, k in calls)
