# Against a running `npm run dev` (RELEASE_TOKEN="local-release-token" in .dev.vars, fresh local database):
# the waitlist, the admin calls, and the old download page staying gone.   python3 test/waitlist.py
import json, re, sys, urllib.error, urllib.parse, urllib.request

B, TOKEN = "http://127.0.0.1:8787", "local-release-token"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


opener = urllib.request.build_opener(NoRedirect)


def call(method, path, data=None, headers=None, form=None):
    h = dict(headers or {})
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        h.setdefault("content-type", "application/x-www-form-urlencoded")
        h.setdefault("origin", B)
    try:
        with opener.open(urllib.request.Request(B + path, data=data, method=method, headers=h)) as r:
            return r.status, r.read().decode(), {k.title(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), {k.title(): v for k, v in e.headers.items()}


def check(label, ok):
    print(("ok   " if ok else "FAIL ") + label)
    if not ok:
        sys.exit(1)


admin = {"authorization": f"Bearer {TOKEN}"}
s, home, _ = call("GET", "/")
check("the front page is the waitlist", s == 200 and "Join the waitlist" in home and "Invite-only" not in home)
check("nothing about downloads, install or source in the public page",
      not re.search(r"open.source|source-available|github|/get|install\.sh|/dl/|marketplace", home, re.I))

s, _, h = call("POST", "/waitlist", form={"email": "maker@example.com", "build": "a plant buddy", "board": "ESP32", "printer": "yes", "updates": "1", "ref": "reddit"})
check("signing up goes to the thanks page", s == 303 and h["Location"].startswith("/waitlist/thanks?t="))
token = h["Location"].split("t=")[1]
s, page, _ = call("GET", h["Location"])
check("the thanks page confirms, with a remove link and no count", "on the list" in page and "number" not in page and f"/waitlist/leave?t={token}" in page)

s, _, h = call("POST", "/waitlist", form={"email": "MAKER@example.com"})
s2, page2, _ = call("GET", h["Location"])
check("signing up twice changes nothing and reveals nothing", h["Location"] == "/waitlist/thanks" and "number" not in page2)

s, page, _ = call("POST", "/waitlist", form={"email": "not-an-email"})
check("a bad email is refused with a reason", s == 400 and "look right" in page and 'aria-invalid="true"' in page)
s, page, _ = call("POST", "/waitlist", form={"email": "x@example.com"}, headers={"origin": "https://evil.example"})
check("a post from another site is refused", s == 400)
s, _, h = call("POST", "/waitlist", form={"email": "bot@example.com", "website": "http://spam"})
check("the bot trap accepts quietly and stores nothing", s == 303)

for i in range(8):
    call("POST", "/waitlist", form={"email": f"flood{i}@example.com"})
s, page, _ = call("POST", "/waitlist", form={"email": "flood-more@example.com"})
check("too many sign-ups from one connection are slowed down", s == 400 and "Too many" in page)

check("admin calls need the token", call("GET", "/api/waitlist/stats")[0] == 401 and call("GET", "/api/waitlist.csv")[0] == 401)
st = json.loads(call("GET", "/api/waitlist/stats", headers=admin)[1])
check("stats count people, boards, printers and sources", st["total"] == 8 and st["wantUpdates"] == 1
      and {"board": "ESP32", "n": 1} in st["boards"] and {"source": "reddit", "n": 1} in st["sources"])
csv = call("GET", "/api/waitlist.csv", headers=admin)[1]
check("the CSV export has everyone, and not the bot", csv.count("\n") == 9 and "maker@example.com" in csv and "bot@" not in csv)

# one release, published the way the build does, so the download page has something to offer
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import build_release  # noqa: E402
out = Path(tempfile.mkdtemp())
rel = build_release.build("2026.12.1.77", out=out, lock_bytes=b"x==1\n")
s, _, _ = call("PUT", f"/api/releases/{rel['version']}", (out / rel["file"]).read_bytes(), {**admin, "x-commit": rel["commit"]})
check("a release is published for the rest of the test", s in (200, 201))
check("the old download page is gone", call("GET", "/get")[0] == 303 and call("GET", "/get")[2]["Location"] == "/")
check("so is the install script", call("GET", "/install.sh")[2]["Location"] == "/")
check("and the list of releases is admin only", call("GET", "/api/releases")[0] == 401)
check("stats work", "total" in json.loads(call("GET", "/api/waitlist/stats", headers=admin)[1]))

s, page, _ = call("GET", f"/waitlist/leave?t={token}")
check("the remove link asks first", s == 200 and "Take me off the list" in page)
s, page, _ = call("POST", f"/waitlist/leave?t={token}", form={})
check("and then deletes them", "off the list" in page and "maker@example.com" not in call("GET", "/api/waitlist.csv", headers=admin)[1])
check("the link is spent", call("GET", f"/waitlist/leave?t={token}")[0] == 404)
robots = call("GET", "/robots.txt")[1]
check("robots keep crawlers off the API and archives", all(f"Disallow: {p}" in robots for p in ("/api/", "/dl/")))
