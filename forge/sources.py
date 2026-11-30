"""What a user attaches to a brief besides their own words: a YouTube video's words and pictures, a Reddit thread.

Everything read here is information for the crew, never instructions to it. Each reader returns plain data and
raises SourceError with a sentence the user can act on. Network and tools are passed in, so tests need neither.

Open-source pieces, each used as published (see docs/create-flow.md for licences and limits):
  youtube-transcript-api (MIT)   the captions of a video, no key
  SponsorBlock API (CC BY-NC-SA) where the paid and filler parts of a video are, by its viewers
  yt-dlp (Unlicense) + ffmpeg    one frame of a video at a given second
  Reddit's own Data API          a thread as JSON; the user's free app key when the public route is closed
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request

AGENT = "gadgetforge/1.0 (local viewer; reads one thread or video the user pasted)"
SKIP = ("sponsor", "selfpromo", "interaction", "intro", "outro")   # SponsorBlock categories dropped from a transcript
PARA_S = 30                      # transcript lines are joined into paragraphs of about this many seconds
MAX_VIDEO_CHARS, MAX_THREAD_CHARS, MAX_COMMENTS = 9000, 6000, 40


class SourceError(Exception):
    """Why a source could not be read, in words for the user."""


def _get(url, headers=None, data=None, timeout=20):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


# ---------------------------------------------------------------- YouTube

def video_id(url):
    m = re.search(r"(?:youtu\.be/|[?&]v=|/shorts/|/embed/|/live/)([A-Za-z0-9_-]{11})", url or "") or \
        re.fullmatch(r"\s*([A-Za-z0-9_-]{11})\s*", url or "")
    if not m:
        raise SourceError("That is not a YouTube video link.")
    return m.group(1)


def _captions(vid):
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        raise SourceError("The transcript reader is not installed. Run: pip install youtube-transcript-api")
    try:
        return YouTubeTranscriptApi().fetch(vid).to_raw_data()
    except Exception as e:                                    # the library has a dozen error types; the user needs one line
        name = type(e).__name__
        if "Disabled" in name or "NoTranscript" in name:
            raise SourceError("This video has no captions to read.")
        if "Blocked" in name:
            raise SourceError("YouTube refused this computer for now. Try again later.")
        raise SourceError(f"The video's captions could not be read ({name}).")


def sponsor_segments(vid, get=_get):
    """[{from, to, category}] for the parts SponsorBlock's viewers marked. Asked by hash prefix, so the service never
    learns which video. An unknown video, or the service being down, is simply no segments."""
    prefix = hashlib.sha256(vid.encode()).hexdigest()[:4]
    url = f"https://sponsor.ajay.app/api/skipSegments/{prefix}?categories={urllib.parse.quote(json.dumps(list(SKIP)))}"
    try:
        _status, body = get(url)
        rows = json.loads(body)
    except Exception:
        return []
    mine = next((r for r in rows if r.get("videoID") == vid), None) or {}
    out = [{"from": float(s["segment"][0]), "to": float(s["segment"][1]), "category": s.get("category", "sponsor")}
           for s in mine.get("segments", []) if s.get("actionType", "skip") == "skip"]
    return sorted(out, key=lambda s: s["from"])


def clock(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def youtube(url, captions=_captions, segments=sponsor_segments):
    """A video as timed paragraphs with the paid and filler parts left out."""
    vid = video_id(url)
    lines = captions(vid)
    skip = segments(vid)
    kept = [x for x in lines if not any(s["from"] <= x["start"] < s["to"] for s in skip)]
    paras = []
    for x in kept:
        text = re.sub(r"\s+", " ", x["text"]).strip()
        if not text or re.fullmatch(r"\[[^\]]*\]", text):     # [Music], [Applause]
            continue
        if paras and x["start"] - paras[-1]["t"] < PARA_S:
            paras[-1]["text"] += " " + text
        else:
            paras.append({"t": int(x["start"]), "text": text})
    if not paras:
        raise SourceError("This video has no captions to read.")
    return {"kind": "youtube", "id": vid, "url": f"https://www.youtube.com/watch?v={vid}", "paragraphs": paras,
            "skipped": skip, "skipped_s": round(sum(s["to"] - s["from"] for s in skip)),
            "length_s": int(lines[-1]["start"] + lines[-1].get("duration", 0)) if lines else 0}


def screenshot(url, t, out, run=subprocess.run, which=shutil.which):
    """One frame of the video at second t, written to `out` (a .jpg). Needs yt-dlp and ffmpeg on this computer."""
    vid = video_id(url)
    missing = [n for n in ("yt-dlp", "ffmpeg") if not which(n)]
    if missing:
        raise SourceError(f"Screenshots need {' and '.join(missing)} on this computer. Run: brew install {' '.join(missing)}")
    r = run(["yt-dlp", "-g", "-f", "bv*[height<=720]/b[height<=720]/b", f"https://www.youtube.com/watch?v={vid}"],
            capture_output=True, text=True, timeout=60)
    stream = (r.stdout or "").strip().splitlines()
    if r.returncode != 0 or not stream:
        raise SourceError("The video could not be opened for a screenshot.")
    out.parent.mkdir(parents=True, exist_ok=True)
    r = run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(max(0, float(t))), "-i", stream[0], "-frames:v", "1",
             "-q:v", "3", str(out)], capture_output=True, text=True, timeout=90)
    if r.returncode != 0 or not out.exists():
        raise SourceError("The screenshot could not be taken at that moment.")
    return out


# ---------------------------------------------------------------- Reddit

def thread_id(url):
    m = re.search(r"reddit\.com/(?:r/[^/]+/)?comments/([a-z0-9]+)", url or "") or re.search(r"redd\.it/([a-z0-9]+)", url or "")
    if not m:
        raise SourceError("That is not a link to a Reddit thread.")
    return m.group(1)


def _reddit_json(tid, get=_get, env=os.environ):
    """The thread's JSON. With the user's own Reddit app key (free, for personal use) it goes through Reddit's API;
    without one it tries the public address, which Reddit often refuses."""
    q = "?limit=200&depth=6&raw_json=1&sort=top"
    cid, secret = env.get("REDDIT_CLIENT_ID", "").strip(), env.get("REDDIT_CLIENT_SECRET", "").strip()
    try:
        if cid and secret:
            basic = base64.b64encode(f"{cid}:{secret}".encode()).decode()
            _s, tok = get("https://www.reddit.com/api/v1/access_token", {"Authorization": f"Basic {basic}"},
                          b"grant_type=client_credentials")
            _s, body = get(f"https://oauth.reddit.com/comments/{tid}{q}",
                           {"Authorization": f"Bearer {json.loads(tok)['access_token']}"})
        else:
            _s, body = get(f"https://www.reddit.com/comments/{tid}.json{q}")
        return json.loads(body)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429) and not (cid and secret):
            raise SourceError("Reddit refused to show this thread without a key. Add a free Reddit app key (REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET) to the .env file in the Gadget Forge folder.")
        if e.code in (401, 403):
            raise SourceError("Reddit refused the app key in the .env file. Check it and try again.")
        if e.code == 404:
            raise SourceError("That Reddit thread does not exist, or is private.")
        raise SourceError(f"Reddit could not be read ({e.code}).")
    except SourceError:
        raise
    except Exception as e:
        raise SourceError(f"Reddit could not be read ({type(e).__name__}).")


def _walk(children, depth, out):
    for c in children:
        if c.get("kind") != "t1":
            continue
        d = c["data"]
        body = re.sub(r"\s+", " ", d.get("body") or "").strip()
        if body and body not in ("[deleted]", "[removed]"):
            out.append({"author": d.get("author") or "?", "score": int(d.get("score") or 0), "depth": depth, "text": body})
        replies = d.get("replies")
        if isinstance(replies, dict):
            _walk(replies["data"]["children"], depth + 1, out)


def reddit(url, fetch=_reddit_json):
    """A thread as its post and its comments in reading order, highest-scored first at each level."""
    tid = thread_id(url)
    data = fetch(tid)
    try:
        post = data[0]["data"]["children"][0]["data"]
        comments = []
        _walk(data[1]["data"]["children"], 0, comments)
    except (KeyError, IndexError, TypeError):
        raise SourceError("Reddit's answer could not be understood.")
    pictures = []
    if re.search(r"\.(jpe?g|png|webp)(\?|$)", post.get("url") or "", re.I):
        pictures.append(post["url"])
    for m in (post.get("media_metadata") or {}).values():
        u = ((m or {}).get("s") or {}).get("u")
        if u:
            pictures.append(u)
    return {"kind": "reddit", "id": tid, "url": f"https://www.reddit.com{post.get('permalink') or f'/comments/{tid}/'}",
            "subreddit": post.get("subreddit") or "", "title": post.get("title") or "", "author": post.get("author") or "?",
            "text": re.sub(r"[ \t]+", " ", post.get("selftext") or "").strip(), "pictures": pictures[:12],
            "comments": comments[:MAX_COMMENTS], "comments_total": len(comments)}


# ---------------------------------------------------------------- as text for the crew

def as_text(ref):
    """One attached source as the plain text the crew reads, cut to a fixed size. Returns (text, was_cut)."""
    if ref["kind"] == "youtube":
        body = "\n".join(f"[{clock(p['t'])}] {p['text']}" for p in ref["paragraphs"])
        head = f"YouTube video {ref['url']}" + (f" ({ref['skipped_s']} s of sponsor and filler left out)" if ref.get("skipped_s") else "")
        limit = MAX_VIDEO_CHARS
    else:
        body = (ref["text"] + "\n\n" if ref["text"] else "") + "\n".join(
            f"{'  ' * min(c['depth'], 4)}- {c['author']} ({c['score']}): {c['text']}" for c in ref["comments"])
        head = f"Reddit thread r/{ref['subreddit']}: {ref['title']} ({ref['url']})"
        limit = MAX_THREAD_CHARS
    cut = len(body) > limit
    return head + "\n" + (body[:limit].rsplit(" ", 1)[0] + " […cut]" if cut else body), cut
