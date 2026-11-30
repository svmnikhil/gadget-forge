# Against a running `npm run dev` (DEV_LOGIN=1 in .dev.vars): sign in, make a key, publish, upload, check the pages.
# Needs clips at /tmp/demo (see the paths below).
import json, re, sys, urllib.request, urllib.error, http.cookiejar
B="http://127.0.0.1:8787"
cj=http.cookiejar.CookieJar(); op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
def call(method, path, data=None, headers=None, raw=False):
    req=urllib.request.Request(B+path, data=data, method=method, headers=headers or {})
    try:
        r=op.open(req); body=r.read(); return r.status, (body if raw else body.decode())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
# the cookie is Secure: allow it over local http
for c in []: pass
s, page = call("POST", "/signin", b"login=nikhil&next=/key", {"content-type":"application/x-www-form-urlencoded"})
for c in cj: c.secure = False
s, page = call("GET", "/key"); print("key page", s, "Make a key" in page)
s, page = call("POST", "/key", b"", {"origin": B}); key = re.search(r"(gfk_[A-Za-z0-9_-]+)", page).group(1); print("key made", key[:8]+"…")
A={"authorization": "Bearer "+key, "content-type":"application/json"}
print("no key:", call("PUT", "/api/listings", b"{}", {"content-type":"application/json"})[0])
listing={"slug":"desk-light","name":"Desk light","brief":"A simple flashlight with a toggle button to click ON/OFF. 500 lumens.",
 "blurb":"A desk indicator light toggled by its push button","cost":32.9,"complexity":"Simple","steps":10,"built":True,
 "checks":[{"name":"Goal spec is testable","ok":True},{"name":"Every net is wired on the breadboard","ok":True},{"name":"Firmware compiles and passes its scenarios","ok":True},{"name":"The body is printable","ok":True}],
 "parts":[{"name":"Arduino Nano","qty":1,"cost":24.95,"vendor":"Canada Robotix","url":"https://canadarobotix.com/"},{"name":"Tactile button 6 mm","qty":1,"cost":0.35,"vendor":"PCBoard.ca","url":"https://www.pcboard.ca/"},{"name":"220 ohm resistor","qty":1,"cost":0.15},{"name":"Half-size breadboard","qty":1,"cost":7.45}],
 "readings":{"done":3,"of":3},"design_sha":"3e26ba33ad1","app_version":"0.9"}
s, r = call("PUT", "/api/listings", json.dumps(listing).encode(), A); r=json.loads(r); print("listing", s, r["status"], r["missing"]); lid=r["id"]
up=lambda n, path, ct: call("PUT", f"/api/listings/{lid}/media/{n}", open(path,"rb").read(), {"authorization":"Bearer "+key,"content-type":ct})
print("14 s video:", up("long.mp4","/tmp/demo/clip14.mp4","video/mp4"))
print("6 s video:", up("working.mp4","/tmp/demo/clip6.mp4","video/mp4")[1])
print("second video:", up("other.mov","/tmp/demo/clip8.mov","video/quicktime"))
print("heic:", up("x.heic","/tmp/demo/whole.jpg","image/heic"))
for n in ("whole.jpg","inside.jpg","in-use.jpg"): last=up(n,"/tmp/demo/"+n,"image/jpeg")
print("after photos:", last[1])
print("draft hidden from others?", call("GET","/api/listings")[1][:80])
s, page = call("GET", "/"); print("home", s, "Desk light" in page)
s, page = call("GET", f"/p/{lid}"); print("project redirect+page", s, "Checked by GadgetForge" in page, "application/ld+json" in page)
print("search miss:", "Nothing matches" in call("GET","/?q=submarine")[1])
s, body = call("GET", "/sitemap.xml"); print("sitemap has project:", f"/p/{lid}-desk-light" in body)
# range request for Safari
m = re.search(r'src="(/media/[^"]+\.mp4)"', page).group(1)
s, b = call("GET", m, headers={"range":"bytes=0-99"}, raw=True); print("range", s, len(b))
s, _ = call("POST", f"/p/{lid}/star", b"", {"origin": B}); print("star ok:", "★ Starred" in call("GET", f"/p/{lid}-desk-light")[1])
print("cross-site star refused:", call("POST", f"/p/{lid}/star", b"", {"origin":"https://evil.example"})[0])
open("/tmp/demo/site_key.txt","w").write(key)
