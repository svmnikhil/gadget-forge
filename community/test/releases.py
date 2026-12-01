# Against a running `npm run dev` (RELEASE_TOKEN="local-release-token" in .dev.vars): publish releases the way the
# GitHub workflow does and check the rules. Builds archives with ../scripts/build_release.py.
#   python3 test/releases.py
import json, subprocess, sys, tempfile, urllib.error, urllib.request
from pathlib import Path

B, TOKEN = "http://127.0.0.1:8787", "local-release-token"
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
import build_release  # noqa: E402

def call(method, path, data=None, headers=None):
    req = urllib.request.Request(B + path, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()

def put(meta, folder, token=TOKEN, version=None, sha=None):
    h = {"authorization": f"Bearer {token}", "x-commit": meta["commit"], "x-sha256": sha or meta["sha256"]}
    return call("PUT", f"/api/releases/{version or meta['version']}", (folder / meta["file"]).read_bytes(), h)

def check(label, ok):
    print(("ok   " if ok else "FAIL ") + label)
    if not ok:
        sys.exit(1)

tmp = Path(tempfile.mkdtemp())
build = 900000 + int(subprocess.check_output(["date", "+%s"]).decode()) % 99999       # fresh build numbers per run
a = build_release.build(f"2026.11.30.{build}", out=tmp / "a", lock_bytes=b"a==1\n")
b = build_release.build(f"2026.11.30.{build + 1}", out=tmp / "b", lock_bytes=b"b==1\n")

check("refused without the release token", put(a, tmp / "a", token="nope")[0] == 401)
check("published", put(a, tmp / "a")[0] == 201)
check("the same upload again is fine (a re-run workflow)", put(a, tmp / "a")[0] == 200)
check("damaged in transit is refused", put(a, tmp / "a", version=f"2026.11.30.{build + 5}", sha="0" * 64)[0] == 422)
check("a release is never replaced", put(b, tmp / "b", version=a["version"], sha=b["sha256"])[0] == 409)
check("a newer one published", put(b, tmp / "b")[0] == 201)
s, line = call("GET", "/api/releases/latest.txt")
check("latest is the newest build", line.decode().split()[0] == b["version"])
s, got = call("POST", f"/api/releases/{b['version']}/withdraw", b"{}", {"authorization": f"Bearer {TOKEN}"})
check("withdrawn is no longer latest", call("GET", "/api/releases/latest.txt")[1].decode().split()[0] != b["version"])
check("withdrawn still downloads by version", call("GET", f"/api/releases/{b['version']}.txt")[0] == 200)
call("POST", f"/api/releases/{b['version']}/withdraw", json.dumps({"withdrawn": False}).encode(), {"authorization": f"Bearer {TOKEN}"})
v, sha, url = call("GET", "/api/releases/latest.txt")[1].decode().split()
s, data = call("GET", url.replace(B, ""))
import hashlib
check("the download matches its checksum", hashlib.sha256(data).hexdigest() == sha)
check("the list of releases is admin only", call("GET", "/api/releases")[0] == 401)
listed = [r["version"] for r in json.loads(call("GET", "/api/releases", headers={"authorization": f"Bearer {TOKEN}"})[1])["releases"]]
check("every version is listed", a["version"] in listed and b["version"] in listed)
code = json.loads(call("POST", "/api/waitlist/invite", b"{}", {"authorization": f"Bearer {TOKEN}", "content-type": "application/json"})[1])["link"].split("invite=")[1]
s, page = call("GET", "/get", headers={"cookie": f"gf_inv={code}"})
check("with an invite, the download page shows the history", a["version"] in page.decode() and b["version"] in page.decode())
check("install.sh offers the newest to an invite", b["version"] in call("GET", f"/install.sh?invite={code}")[1].decode())
check("and nothing without one", call("GET", "/install.sh")[0] == 403)
check("releases are not reachable through /media", call("GET", f"/media/rel/{a['version']}/{a['file']}")[0] == 404)
