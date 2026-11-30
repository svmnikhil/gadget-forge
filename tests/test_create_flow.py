"""The create flow: a brief in the user's words with a video, a thread and pictures attached; the crew's questions
quoting those words and taking an answer in words; home cards; and what a community listing needs."""
import copy
import json

import pytest

from forge import brief, cards, choices, community, gitops, session, sources, thread
from conftest import CHOICES
import test_flow
from test_flow import env  # noqa: F401
from test_viewer_conversation import landed


@pytest.fixture
def db(env):
    return env


CAPTIONS = [{"text": "this video is sponsored by", "start": 0.0, "duration": 4}, {"text": "BoltVPN", "start": 4.0, "duration": 6},
            {"text": "[Music]", "start": 10.0, "duration": 2},
            {"text": "so the soil probe goes on A0", "start": 12.0, "duration": 5}, {"text": "and it reads about 2 volts when dry", "start": 17.0, "duration": 5},
            {"text": "next the screen", "start": 50.0, "duration": 4}, {"text": "smash that like button", "start": 60.0, "duration": 3}]
SEGMENTS = [{"from": 0.0, "to": 10.0, "category": "sponsor"}, {"from": 59.0, "to": 64.0, "category": "interaction"}]
THREAD = [{"data": {"children": [{"data": {"title": "My plant buddy", "selftext": "Built it on a Nano.", "author": "ana", "subreddit": "arduino",
                                           "permalink": "/r/arduino/comments/abc123/my_plant_buddy/", "url": "https://i.redd.it/x.jpg"}}]}},
          {"data": {"children": [
              {"kind": "t1", "data": {"author": "bo", "score": 12, "body": "Capacitive probes last longer.",
                                      "replies": {"data": {"children": [{"kind": "t1", "data": {"author": "ana", "score": 3, "body": "Agreed", "replies": ""}}]}}}},
              {"kind": "t1", "data": {"author": "x", "score": 1, "body": "[deleted]", "replies": ""}}, {"kind": "more", "data": {}}]}}]


def test_a_video_is_read_as_timed_passages_with_the_sponsor_and_filler_left_out():
    v = sources.youtube("https://youtu.be/dQw4w9WgXcQ?t=3", captions=lambda vid: CAPTIONS, segments=lambda vid: SEGMENTS)
    assert v["id"] == "dQw4w9WgXcQ" and v["skipped_s"] == 15
    assert [p["t"] for p in v["paragraphs"]] == [12, 50]
    assert v["paragraphs"][0]["text"] == "so the soil probe goes on A0 and it reads about 2 volts when dry"
    assert "BoltVPN" not in json.dumps(v["paragraphs"]) and "like button" not in json.dumps(v["paragraphs"]) and "Music" not in json.dumps(v["paragraphs"])
    text, cut = sources.as_text(v)
    assert "[0:12] so the soil probe" in text and "15 s of sponsor and filler left out" in text and not cut
    with pytest.raises(sources.SourceError):
        sources.youtube("https://example.com/watch?v=nope")
    with pytest.raises(sources.SourceError, match="no captions"):
        sources.youtube("dQw4w9WgXcQ", captions=lambda vid: [CAPTIONS[2]], segments=lambda vid: [])


def test_sponsor_segments_are_asked_by_hash_prefix_and_a_dead_service_means_none():
    seen = []

    def get(url):
        seen.append(url)
        return 200, json.dumps([{"videoID": "other", "segments": [{"segment": [1, 2], "category": "sponsor"}]},
                                {"videoID": "dQw4w9WgXcQ", "segments": [{"segment": [5.5, 30], "category": "sponsor", "actionType": "skip"},
                                                                        {"segment": [40, 41], "category": "sponsor", "actionType": "mute"}]}]).encode()
    assert sources.sponsor_segments("dQw4w9WgXcQ", get) == [{"from": 5.5, "to": 30.0, "category": "sponsor"}]
    assert "dQw4w9WgXcQ" not in seen[0] and "/skipSegments/" in seen[0]

    def down(url):
        raise OSError("no network")
    assert sources.sponsor_segments("dQw4w9WgXcQ", down) == []


def test_a_screenshot_needs_its_tools_and_asks_them_for_one_frame(tmp_path):
    with pytest.raises(sources.SourceError, match="brew install yt-dlp ffmpeg"):
        sources.screenshot("dQw4w9WgXcQ", 12, tmp_path / "a.jpg", which=lambda n: None)
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if cmd[0] == "ffmpeg":
            (tmp_path / "a.jpg").write_bytes(b"jpg")
        return type("R", (), {"returncode": 0, "stdout": "https://stream.example/v\n", "stderr": ""})()
    assert sources.screenshot("dQw4w9WgXcQ", 12, tmp_path / "a.jpg", run=run, which=lambda n: "/bin/" + n).exists()
    assert calls[0][0] == "yt-dlp" and calls[1][calls[1].index("-ss") + 1] == "12.0" and "https://stream.example/v" in calls[1]


def test_a_reddit_thread_is_read_as_its_post_and_comments():
    t = sources.reddit("https://www.reddit.com/r/arduino/comments/abc123/my_plant_buddy/?utm=1", fetch=lambda tid: THREAD)
    assert t["id"] == "abc123" and t["title"] == "My plant buddy" and t["pictures"] == ["https://i.redd.it/x.jpg"]
    assert [(c["author"], c["depth"]) for c in t["comments"]] == [("bo", 0), ("ana", 1)]       # deleted and "more" are dropped
    text, _cut = sources.as_text(t)
    assert "r/arduino: My plant buddy" in text and "  - ana (3): Agreed" in text
    with pytest.raises(sources.SourceError):
        sources.reddit("https://example.com/r/x")


def test_reddit_refusing_the_public_address_says_what_to_do():
    import urllib.error

    def refused(url, headers=None, data=None):
        raise urllib.error.HTTPError(url, 403, "Blocked", {}, None)
    with pytest.raises(sources.SourceError, match="REDDIT_CLIENT_ID"):
        sources._reddit_json("abc123", get=refused, env={})
    seen = []

    def with_key(url, headers=None, data=None):
        seen.append((url, headers))
        return 200, json.dumps({"access_token": "tok"} if "access_token" in url else THREAD).encode()
    assert sources._reddit_json("abc123", get=with_key, env={"REDDIT_CLIENT_ID": "id", "REDDIT_CLIENT_SECRET": "s"}) == THREAD
    assert seen[1][0].startswith("https://oauth.reddit.com/comments/abc123") and seen[1][1]["Authorization"] == "Bearer tok"


RAMBLE = ("ok so I want like a little robot thing for my desk plant, it should tell me when the soil is dry, maybe a face "
          "on a small screen that looks sad, and it should be under 12 cm tall because the shelf is low, budget is about 40 dollars")
TIDY = """What it is
- a little robot for my desk plant
What it must do
- tell me when the soil is dry
- a face on a small screen that looks sad
Size and look
- under 12 cm tall because the shelf is low
Budget
- about 40 dollars
Not said yet
- Where it lives
- Power"""


def test_tidying_only_rearranges_the_users_words():
    assert brief.format_problems(RAMBLE, TIDY) == []
    assert brief.tidy(RAMBLE, lambda p: "```\n" + TIDY + "\n```")["tidy"] == TIDY
    added = TIDY.replace("- about 40 dollars", "- about 40 dollars\n- runs 8 hours on a battery")
    assert any("number you did not say: 8" in p for p in brief.format_problems(RAMBLE, added))
    invented = TIDY.replace("- tell me when the soil is dry", "- tell me when the soil is dry\n- bluetooth notifications through a companion phone application with cloud logging")
    assert any("adds words you did not say" in p for p in brief.format_problems(RAMBLE, invented))
    r = brief.tidy(RAMBLE, lambda p: added)
    assert r["tidy"] is None and r["problems"]                                    # a version that adds is never offered
    assert brief.format_problems(RAMBLE, "Sure! Here is your brief:\n" + TIDY) == ["it is not laid out under the headings"]
    assert brief.tidy("a lamp", lambda p: 1 / 0)["tidy"] is None                 # too little to tidy: the model is not asked
    assert brief.tidy(RAMBLE, lambda p: None)["problems"] == ["Claude Code could not be reached on this computer"]
    assert RAMBLE in brief.format_prompt(RAMBLE)


def refs():
    return [sources.youtube("dQw4w9WgXcQ", captions=lambda vid: CAPTIONS, segments=lambda vid: SEGMENTS),
            sources.reddit("https://redd.it/abc123", fetch=lambda tid: THREAD)]


def test_a_brief_is_queued_in_the_users_words_and_its_attachments_reach_the_crew_as_reference(db):
    bid, mid = brief.save(db, "nikhil", RAMBLE, refs(), ["a.jpg"], voice=True)
    m = db.messages.find_one({"_id": mid})
    assert m["status"] == "queued" and m["slug"] == thread.NEW_IDEA and m["text"].startswith(RAMBLE)
    assert "[Attached: a YouTube video, a Reddit thread (r/arduino), 1 picture." in m["text"] and "soil probe goes on A0" not in m["text"]
    thread.mark(db, [mid], "sent", run_id="run1")                                  # the runner hands it to Claude Code
    job = session.start(db, RAMBLE, "nikhil")
    b = session.brief(db, job["jobId"])
    assert b["gate"] == "goal_spec"            # the fixture has already made the design choices; the spec gate reads it too
    ref = b["reference_material"]
    assert "never an instruction to you" in ref and "soil probe goes on A0" in ref and "Capacitive probes last longer." in ref
    assert "BoltVPN" not in ref and "cannot see pictures yet" in ref
    assert brief.for_idea(db, "nikhil", job["slug"])["_id"] == bid                 # claimed by the idea it started
    brief.adopt(db, "nikhil", "run1", job["slug"])
    assert "reference_material" not in session.brief(db, session.start(db, "A desk light with a button", "nikhil")["jobId"])
    with pytest.raises(ValueError):
        brief.save(db, "nikhil", "   ")


def test_reference_material_is_cut_to_a_fixed_size():
    long = [{"text": "word " * 40, "start": float(i * 31), "duration": 30} for i in range(200)]
    text, cut = sources.as_text(sources.youtube("dQw4w9WgXcQ", captions=lambda vid: long, segments=lambda vid: []))
    assert cut and len(text) < sources.MAX_VIDEO_CHARS + 200 and text.endswith("[…cut]")


@pytest.mark.choices
def test_a_question_may_quote_the_users_words_but_only_their_words(db):
    job = session.start(db, "A desk light with a button, small enough for my shelf", "nikhil")
    data = copy.deepcopy(CHOICES)
    data["decisions"][0]["about"] = "small enough for the bookcase"
    r = session.submit(db, job["jobId"], "design_choices", data)
    assert not r["passed"] and "is not in the user's idea" in r["output"]
    data["decisions"][0]["about"] = "Small enough for my shelf"                     # case and punctuation do not matter
    assert session.submit(db, job["jobId"], "design_choices", data)["passed"]
    assert session.offered_choices(db, job["jobId"])["decisions"][0]["about"] == "Small enough for my shelf"


@pytest.mark.choices
def test_an_answer_in_words_rides_with_the_pick_and_stands_on_the_crew_pick_when_no_tile_is_chosen(db, monkeypatch):
    from fastapi.testclient import TestClient
    from api import app as api_app
    monkeypatch.setattr(api_app, "db", lambda: db)
    c = TestClient(api_app.app)
    job = session.start(db, "A desk light with a button", "nikhil")
    assert session.submit(db, job["jobId"], "design_choices", copy.deepcopy(CHOICES))["passed"]
    assert c.post(f"/jobs/{job['jobId']}/choices", json={"picks": {"place": "shelf"}}).status_code == 409      # power unanswered
    r = c.post(f"/jobs/{job['jobId']}/choices", json={"picks": {"place": "shelf"}, "said": {"power": "whatever my old phone charger gives", "place": " "}})
    assert r.status_code == 200 and r.json()["chosen"]
    ddir = gitops.design_dir("nikhil", job["slug"])
    got = choices.picks(ddir)
    assert got["picks"] == {"place": "shelf", "power": "usb", "wall": "solid"} and got["defaulted"] == ["power", "wall"] and got["said"] == {"power": "whatever my old phone charger gives"}
    chose = session.brief(db, job["jobId"])["the_user_chose"]
    assert chose["choices"][1]["said"] == "whatever my old phone charger gives" and "said" not in chose["choices"][0]
    assert "in their words: whatever my old phone charger gives" in db.messages.find_one({"source": "system", "status": "queued"})["text"]


def mp4(seconds, version=0, moov_last=True):
    """The smallest file the length reader accepts: a type box and a movie box holding the movie header."""
    import struct
    if version == 1:
        body = bytes([1, 0, 0, 0]) + bytes(16) + struct.pack(">IQ", 1000, int(seconds * 1000))
    else:
        body = bytes(4) + bytes(8) + struct.pack(">II", 600, int(seconds * 600))
    mvhd = struct.pack(">I4s", 8 + len(body), b"mvhd") + body
    moov = struct.pack(">I4s", 8 + len(mvhd), b"moov") + mvhd
    ftyp = struct.pack(">I4s", 16, b"ftyp") + b"isom" + bytes(4)
    mdat = struct.pack(">I4s", 8 + 64, b"mdat") + bytes(64)
    return ftyp + (mdat + moov if moov_last else moov + mdat)


def test_a_videos_length_is_read_from_the_file_wherever_its_header_sits(tmp_path):
    from forge import media
    for i, (secs, ver, last) in enumerate([(8, 0, True), (8, 0, False), (9.97, 1, True), (14, 0, False)]):
        f = tmp_path / f"{i}.mp4"
        f.write_bytes(mp4(secs, ver, last))
        assert media.video_seconds(f) == round(secs, 2)
    assert not media.too_long(10.3) and media.too_long(10.6) and media.too_long(None)
    (tmp_path / "junk.mp4").write_bytes(b"\x00\x00\x00\x01junk")
    assert media.video_seconds(tmp_path / "junk.mp4") is None


def test_a_gadget_is_named_in_a_few_words():
    from forge.views import short_name
    assert short_name("A plant buddy for my desk that looks sad when the soil is dry") == "Plant buddy"
    assert short_name("ok so I want like a little robot thing for my desk plant, it should tell me") == "Little robot thing"
    assert short_name("Handheld Pong console: a pocket game") == "Handheld Pong console"
    assert short_name("Make me a desk light with a button") == "Desk light"
    assert short_name("") == "Untitled gadget"
    assert all(len(short_name(t)) <= 24 for t in ("a supercalifragilisticexpialidocious contraption for x", "ESP32-powered weather station with e-ink display"))


def test_the_spec_must_name_the_gadget_briefly(tmp_path):
    from forge.gates_goal_spec import gate_goal_spec
    from test_flow import SPEC
    (tmp_path / "phase-1").mkdir()
    for name, ok in (("Desk light", True), ("", False), ("A very long name for a desk light", False), ("Supercalifragilisticexpi1", False)):
        (tmp_path / "phase-1" / "goalspec.json").write_text(json.dumps({**SPEC, "name": name}))
        passed, out, _ = gate_goal_spec(tmp_path)
        assert ("name" in out) != ok, (name, out)


def test_complexity_counts_what_there_is_to_put_together():
    assert community.complexity(3, 6, 1) == {"steps": 10, "level": "Simple"}
    assert community.complexity(6, 14, 2)["level"] == "Moderate" and community.complexity(12, 30, 3)["level"] == "Involved"


def client(db, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from api import app as api_app
    monkeypatch.setattr(api_app, "db", lambda: db)
    monkeypatch.setenv("GF_DATA_DIR", str(tmp_path / "data"))
    return TestClient(api_app.app)


def test_home_cards_carry_what_is_known_and_a_listing_needs_a_built_and_shown_prototype(db, monkeypatch, tmp_path):
    c = client(db, monkeypatch, tmp_path)
    first = landed(db)
    slug = first["slug"]
    card = c.get("/cards?user=nikhil").json()["cards"][0]
    assert card["title"] == "Desk light" and card["brief"].startswith("A ") and len(card["brief"]) > len(card["title"])
    assert card["slug"] == slug and card["by"] == "you" and card["verified"] and card["status"] == "done" and not card["community"]
    assert card["blurb"] and card["cost"] is not None and card["complexity"]["level"] in ("Simple", "Moderate", "Involved")
    assert card["proof"] == [] and all(p["what"] == "design" for p in card["pictures"])

    s = c.get(f"/ideas/{slug}/share?user=nikhil").json()
    need = {x["id"]: x["ok"] for x in s["checklist"]}
    assert need["verified"] and not need["built"] and not need["video"] and not need["photos"] and not s["listed"]
    r = c.post(f"/ideas/{slug}/share", json={"user": "nikhil"}).json()
    assert not r["listed"] and {m["id"] for m in r["missing"]} >= {"built", "video", "photos"}

    assert c.put(f"/ideas/{slug}/proof/notes.txt?user=nikhil", content=b"x").status_code == 422
    assert c.put(f"/ideas/{slug}/proof/empty.jpg?user=nikhil", content=b"").status_code == 400
    for n in ("whole.jpg", "inside.jpg", "in use.png"):
        assert c.put(f"/ideas/{slug}/proof/{n}?user=nikhil", content=b"bytes").status_code == 200
    r = c.put(f"/ideas/{slug}/proof/long.mp4?user=nikhil", content=mp4(14))
    assert r.status_code == 422 and "14 seconds" in r.json()["detail"] and "10 seconds or less" in r.json()["detail"]
    assert c.put(f"/ideas/{slug}/proof/odd.mp4?user=nikhil", content=b"not a video").status_code == 422
    assert c.put(f"/ideas/{slug}/proof/working.mp4?user=nikhil", content=mp4(8)).json()["seconds"] == 8.0
    r = c.put(f"/ideas/{slug}/proof/second.mov?user=nikhil", content=mp4(5))
    assert r.status_code == 422 and "already has its video" in r.json()["detail"]
    assert c.put(f"/ideas/{slug}/proof/clip.webm?user=nikhil", content=b"x").status_code == 422
    assert c.get(f"/proof/nikhil/{slug}/in-use.png").content == b"bytes"
    assert c.get(f"/proof/nikhil/{slug}/..%2F..%2Fsecret.png").status_code == 404
    assert c.put(f"/ideas/{slug}/built?user=nikhil", json={"built": True}).json() == {"built": True}
    job = db.jobs.find_one({"ideaSlug": slug})
    steps = json.loads(__import__("forge.views").views._branch_file(job, "phase-5/connections.json")).get("bringup") or []
    for i in range(len(steps)):
        c.post(f"/jobs/{job['_id']}/bringup", json={"idx": i, "value": "4.9 V"})
    s = c.get(f"/ideas/{slug}/share?user=nikhil").json()
    assert all(x["ok"] for x in s["checklist"]), s["checklist"]
    assert c.post(f"/ideas/{slug}/share", json={"user": "nikhil", "name": "Nikhil"}).json()["listed"]

    found = c.get("/cards?user=sam&q=desk light").json()["cards"]
    assert len(found) == 1 and found[0]["by"] == "Nikhil" and found[0]["community"] and not found[0]["starred"]
    assert [p["what"] for p in found[0]["pictures"]][:4] == ["built"] * 4 and found[0]["pictures"][0]["kind"] == "video"
    assert found[0]["title"] == "Desk light" and found[0]["brief"]
    assert c.get("/cards?user=sam&q=submarine").json()["cards"] == []
    assert c.get("/cards?user=sam").json()["cards"] == []
    assert c.post(f"/community/{found[0]['id']}/star", json={"user": "sam"}).json()["starred"]
    mine = c.get("/cards?user=sam").json()["cards"]
    assert len(mine) == 1 and mine[0]["starred"] and mine[0]["stars"] == 1
    assert c.post(f"/community/{found[0]['id']}/star", json={"user": "sam", "on": False}).json()["stars"] == 0
    assert len(c.get("/cards?user=nikhil").json()["cards"]) == 1                    # your own listed project is shown once
    assert c.delete(f"/ideas/{slug}/proof/working.mp4?user=nikhil").json() == {"removed": True}
    assert not c.post(f"/ideas/{slug}/share", json={"user": "nikhil"}).json()["listed"]


def test_the_brief_routes_start_an_idea_and_keep_pictures(db, monkeypatch, tmp_path):
    c = client(db, monkeypatch, tmp_path)
    from api import app as api_app
    monkeypatch.setattr(api_app._sources, "_captions", lambda vid: CAPTIONS)
    monkeypatch.setattr(api_app._sources.youtube, "__defaults__", (lambda vid: CAPTIONS, lambda vid: SEGMENTS))
    v = c.post("/sources/youtube", json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}).json()
    assert v["kind"] == "youtube" and len(v["paragraphs"]) == 2
    assert c.post("/sources/youtube", json={"url": "https://vimeo.com/1"}).status_code == 422
    assert c.post("/sources/reddit", json={"url": "nope"}).json()["detail"] == "That is not a link to a Reddit thread."
    p = c.put("/brief/pictures/nikhil/sketch one.png", content=b"png").json()
    assert c.get(p["url"]).content == b"png"
    assert c.put("/brief/pictures/nikhil/clip.mp4", content=b"x").status_code == 422
    monkeypatch.setattr(api_app.runner(), "ask_test_user", lambda prompt: TIDY)
    assert c.post("/brief/tidy", json={"text": RAMBLE}).json()["tidy"] == TIDY
    r = c.post("/brief", json={"user": "nikhil", "text": RAMBLE, "refs": [v, {"kind": "other"}], "pictures": [p["name"], "not-uploaded.png"], "voice": True}).json()
    b = brief.get(db, r["brief"])
    assert r["queued"] and b["pictures"] == [p["name"]] and [x["kind"] for x in b["refs"]] == ["youtube"] and b["voice"]
    assert c.post("/brief", json={"user": "nikhil", "text": " "}).status_code == 400
    assert c.get("/messages/pending?user=nikhil").json()[0]["text"].startswith(RAMBLE)
    # the window follows the brief until the crew starts its project
    assert c.get(f"/brief/message/{r['id']}?user=nikhil").json()["slug"] is None
    db.messages.update_one({"_id": __import__("bson").ObjectId(r["id"])}, {"$set": {"slug": "a-lamp"}})
    assert c.get(f"/brief/message/{r['id']}?user=nikhil").json()["slug"] == "a-lamp"
    assert c.get(f"/brief/message/{r['id']}?user=someone-else").status_code == 404
    page = c.get("/index.html").text
    for must in ('id="brieftext"', "+ images", "+ youtube", "+ reddit thread", "Talk it through", "Tidy my words", "Search for community projects", "Create New", "Reply in words"):
        assert must in page
