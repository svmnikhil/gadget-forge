// GadgetForge community site: one Cloudflare Worker.
//
// Pages: / (projects, search), /p/<id>-<slug> (a project), /m/<login> (a maker), /get, /signin, /key.
// API for the GadgetForge app, with the maker's key as a Bearer token:
//   PUT  /api/listings                 create or update a listing from the app's card
//   PUT  /api/listings/<id>/media/<n>  add a photo, or the one video of at most 10 seconds
//   DELETE /api/listings/<id>/media/<n>
//   PUT  /api/listings/<id>/design     the design folder as a zip, so anyone can check it again or remix it
//   GET  /api/listings?q=              listed projects, for the app's search
// A listing is shown only once it meets the same five rules the app shows the maker.

import { esc, homePage, projectPage, makerPage, getPage, keyPage, signinPage, messagePage } from "./html.js";
import { safeName, videoSeconds, tooLong, MAX_PHOTO_BYTES, MAX_VIDEO_BYTES, MAX_VIDEO_S, NEED_PHOTOS, NEED_VIDEOS } from "./media.js";

const now = () => Math.floor(Date.now() / 1000);
const DAY = 86400;
const MAX_DESIGN_BYTES = 20 * 1024 * 1024;
const enc = new TextEncoder();

const json = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json; charset=utf-8" } });
const html = (body, status = 200, extra = {}) => new Response(body, { status, headers: { "content-type": "text/html; charset=utf-8", ...extra } });
const redirect = (to, extra = {}) => new Response(null, { status: 303, headers: { location: to, ...extra } });
const fail = (msg, status = 400) => json({ detail: msg }, status);

async function sha256(s) {
  const d = await crypto.subtle.digest("SHA-256", enc.encode(s));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
function b64url(bytes) {
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
async function hmac(secret, msg) {
  const k = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return b64url(new Uint8Array(await crypto.subtle.sign("HMAC", k, enc.encode(msg))));
}

// ---------------------------------------------------------------- who is asking

function cookie(req, name) {
  const m = (req.headers.get("cookie") || "").match(new RegExp(`(?:^|;\\s*)${name}=([^;]+)`));
  return m ? decodeURIComponent(m[1]) : null;
}

async function sessionCookie(env, login) {
  const exp = now() + 30 * DAY, val = `${login}.${exp}`;
  return `gf_s=${encodeURIComponent(`${val}.${await hmac(env.SESSION_SECRET, val)}`)}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${30 * DAY}`;
}

async function me(req, env) {
  const c = cookie(req, "gf_s");
  if (!c || !env.SESSION_SECRET) return null;
  const i = c.lastIndexOf("."), val = c.slice(0, i), sig = c.slice(i + 1), [login, exp] = val.split(".");
  if (!login || Number(exp) < now() || sig !== (await hmac(env.SESSION_SECRET, val))) return null;
  return env.DB.prepare("SELECT login, name, avatar FROM makers WHERE login = ?").bind(login).first();
}

async function maker(req, env) {
  const m = (req.headers.get("authorization") || "").match(/^Bearer\s+(\S+)$/);
  if (!m) return null;
  return env.DB.prepare("SELECT login FROM makers WHERE key_hash = ?").bind(await sha256(m[1])).first();
}

// A form post with the session cookie must come from this site.
const sameOrigin = (req) => { const o = req.headers.get("origin"); return !o || o === new URL(req.url).origin; };

// ---------------------------------------------------------------- listings

const LISTED = "status = 'listed'";

async function withMedia(env, rows) {
  if (!rows.length) return rows;
  const ids = rows.map((r) => r.id);
  const media = (await env.DB.prepare(`SELECT listing, name, kind, seconds, r2key FROM media WHERE listing IN (${ids.map(() => "?").join(",")})
    ORDER BY kind = 'video' DESC, created`).bind(...ids).all()).results;
  const stars = (await env.DB.prepare(`SELECT listing, COUNT(*) n FROM stars WHERE listing IN (${ids.map(() => "?").join(",")}) GROUP BY listing`).bind(...ids).all()).results;
  return rows.map((r) => ({ ...r, checks: JSON.parse(r.checks || "[]"), parts: JSON.parse(r.parts || "[]"),
    media: media.filter((m) => m.listing === r.id), stars: (stars.find((s) => s.listing === r.id) || {}).n || 0 }));
}

async function search(env, q, limit = 60) {
  const words = String(q || "").toLowerCase().match(/[a-z0-9]{2,}/g) || [];
  const where = [LISTED, ...words.map(() => "(lower(name) LIKE ? OR lower(blurb) LIKE ? OR lower(brief) LIKE ? OR lower(maker) LIKE ?)")];
  const binds = words.flatMap((w) => Array(4).fill(`%${w}%`));
  const rows = (await env.DB.prepare(`SELECT l.*, (SELECT COUNT(*) FROM stars s WHERE s.listing = l.id) st FROM listings l WHERE ${where.join(" AND ")}
    ORDER BY st DESC, updated DESC LIMIT ?`).bind(...binds, limit).all()).results;
  return withMedia(env, rows);
}

// The five rules, from what the site itself holds (media) and what the app reported (checks, built, readings).
async function missing(env, l) {
  const counts = (await env.DB.prepare("SELECT kind, COUNT(*) n FROM media WHERE listing = ? GROUP BY kind").bind(l.id).all()).results;
  const n = (k) => (counts.find((c) => c.kind === k) || {}).n || 0;
  const checks = JSON.parse(l.checks || "[]");
  const out = [];
  if (!checks.length || checks.some((c) => !c.ok)) out.push("every check passed");
  if (!l.built) out.push("a built prototype");
  if (n("video") < NEED_VIDEOS) out.push(`a video of it working (${MAX_VIDEO_S} s or less)`);
  if (n("photo") < NEED_PHOTOS) out.push(`${NEED_PHOTOS - n("photo")} more photo${NEED_PHOTOS - n("photo") === 1 ? "" : "s"}`);
  if (l.readings_done < l.readings_of) out.push("every meter reading");
  return out;
}

async function restate(env, id) {
  const l = await env.DB.prepare("SELECT * FROM listings WHERE id = ?").bind(id).first();
  if (!l || l.status === "hidden") return { listing: l, missing: [] };
  const miss = await missing(env, l);
  const status = miss.length ? "draft" : "listed";
  if (status !== l.status) await env.DB.prepare("UPDATE listings SET status = ?, updated = ? WHERE id = ?").bind(status, now(), id).run();
  return { listing: { ...l, status }, missing: miss };
}

const clip = (s, n) => (s == null ? null : String(s).slice(0, n));

async function upsertListing(env, who, b) {
  const slug = String(b.slug || "").toLowerCase();
  if (!/^[a-z0-9][a-z0-9-]{0,80}$/.test(slug)) return fail("The project needs a slug of lowercase letters, digits and dashes.");
  const name = clip(String(b.name || "").trim(), 40);
  if (!name) return fail("The project needs a name.");
  const checks = (Array.isArray(b.checks) ? b.checks : []).slice(0, 60).map((c) => ({ name: clip(c.name, 160), ok: !!c.ok }));
  const parts = (Array.isArray(b.parts) ? b.parts : []).slice(0, 80).map((p) => ({ name: clip(p.name, 160), qty: Math.max(1, Math.min(999, Number(p.qty) || 1)),
    cost: p.cost == null ? null : Math.round(Number(p.cost) * 100) / 100, vendor: clip(p.vendor, 80), url: /^https:\/\//.test(p.url || "") ? clip(p.url, 400) : null }));
  const r = b.readings || {};
  const vals = [name, clip(b.brief, 2000), clip(b.blurb, 400), b.cost == null ? null : Number(b.cost), clip(b.complexity, 20), Number(b.steps) || null,
    JSON.stringify(checks), JSON.stringify(parts), Math.max(0, Number(r.done) || 0), Math.max(0, Number(r.of) || 0), b.built ? 1 : 0,
    clip(b.design_sha, 64), clip(b.app_version, 40), now()];
  const row = await env.DB.prepare(`INSERT INTO listings (maker, slug, name, brief, blurb, cost, complexity, steps, checks, parts, readings_done, readings_of, built,
      design_sha, app_version, updated, created) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT (maker, slug) DO UPDATE SET name = excluded.name, brief = excluded.brief, blurb = excluded.blurb, cost = excluded.cost,
      complexity = excluded.complexity, steps = excluded.steps, checks = excluded.checks, parts = excluded.parts, readings_done = excluded.readings_done,
      readings_of = excluded.readings_of, built = excluded.built, design_sha = excluded.design_sha, app_version = excluded.app_version, updated = excluded.updated
    RETURNING id`).bind(who.login, slug, ...vals, now()).first();
  const st = await restate(env, row.id);
  return json({ id: row.id, url: `${new URL(env.__origin).origin}/p/${row.id}-${slug}`, status: st.listing.status, missing: st.missing });
}

async function ownListing(env, who, id) {
  return env.DB.prepare("SELECT * FROM listings WHERE id = ? AND maker = ?").bind(Number(id), who.login).first();
}

async function addMedia(req, env, who, id, rawName) {
  const l = await ownListing(env, who, id);
  if (!l) return fail("No such project of yours.", 404);
  let f;
  try { f = safeName(decodeURIComponent(rawName)); } catch (e) { return fail(e.message, 422); }
  const size = Number(req.headers.get("content-length") || 0);
  const cap = f.kind === "video" ? MAX_VIDEO_BYTES : MAX_PHOTO_BYTES;
  if (size > cap) return fail(f.kind === "video" ? "That video is over 50 MB. Export it at 1080p and add it again." : "That photo is over 15 MB.", 413);
  const buf = await req.arrayBuffer();
  if (!buf.byteLength) return fail("That file is empty.");
  if (buf.byteLength > cap) return fail("That file is too large.", 413);
  let seconds = null;
  if (f.kind === "video") {
    const other = await env.DB.prepare("SELECT name FROM media WHERE listing = ? AND kind = 'video' AND name != ?").bind(l.id, f.name).first();
    if (other) return fail("This project already has its video. Remove it to add a different one.", 422);
    seconds = videoSeconds(buf);
    if (seconds == null) return fail("The video's length could not be read. Record it with your phone's camera as MP4 or MOV and add it again.", 422);
    if (tooLong(seconds)) return fail(`That video is ${Math.round(seconds)} seconds. Keep it to ${MAX_VIDEO_S} seconds or less: trim it and add it again.`, 422);
  }
  const key = `l/${l.id}/${crypto.randomUUID().slice(0, 8)}-${f.name}`;
  const old = await env.DB.prepare("SELECT r2key FROM media WHERE listing = ? AND name = ?").bind(l.id, f.name).first();
  await env.MEDIA.put(key, buf, { httpMetadata: { contentType: f.type, cacheControl: "public, max-age=31536000, immutable" } });
  await env.DB.prepare(`INSERT INTO media (listing, name, kind, seconds, bytes, r2key, created) VALUES (?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT (listing, name) DO UPDATE SET kind = excluded.kind, seconds = excluded.seconds, bytes = excluded.bytes, r2key = excluded.r2key, created = excluded.created`)
    .bind(l.id, f.name, f.kind, seconds, buf.byteLength, key, now()).run();
  if (old) await env.MEDIA.delete(old.r2key);
  const st = await restate(env, l.id);
  return json({ name: f.name, kind: f.kind, seconds, status: st.listing.status, missing: st.missing });
}

async function dropMedia(env, who, id, rawName) {
  const l = await ownListing(env, who, id);
  if (!l) return fail("No such project of yours.", 404);
  const m = await env.DB.prepare("SELECT r2key FROM media WHERE listing = ? AND name = ?").bind(l.id, decodeURIComponent(rawName)).first();
  if (m) {
    await env.MEDIA.delete(m.r2key);
    await env.DB.prepare("DELETE FROM media WHERE listing = ? AND name = ?").bind(l.id, decodeURIComponent(rawName)).run();
  }
  const st = await restate(env, l.id);
  return json({ removed: !!m, status: st.listing.status, missing: st.missing });
}

async function putDesign(req, env, who, id) {
  const l = await ownListing(env, who, id);
  if (!l) return fail("No such project of yours.", 404);
  const buf = await req.arrayBuffer();
  const zip = buf.byteLength > 4 && new Uint8Array(buf, 0, 2)[0] === 0x50 && new Uint8Array(buf, 0, 2)[1] === 0x4b;
  if (!zip) return fail("Send the design folder as a zip file.", 422);
  if (buf.byteLength > MAX_DESIGN_BYTES) return fail("The design is over 20 MB.", 413);
  await env.MEDIA.put(`d/${l.id}/design.zip`, buf, { httpMetadata: { contentType: "application/zip" } });
  return json({ design: `/p/${l.id}/design.zip` });
}

// Photos and videos, with range requests so Safari can play a video.
async function serveObject(req, env, key, download) {
  const obj = await env.MEDIA.get(key, { range: req.headers });
  if (!obj) return new Response("Not found", { status: 404 });
  const h = new Headers();
  obj.writeHttpMetadata(h);
  h.set("etag", obj.httpEtag);
  h.set("accept-ranges", "bytes");
  if (download) h.set("content-disposition", `attachment; filename="${download}"`);
  if (obj.range && req.headers.get("range")) {
    const off = "offset" in obj.range ? obj.range.offset : obj.size - obj.range.suffix;
    const len = "length" in obj.range ? obj.range.length : obj.size - off;
    h.set("content-range", `bytes ${off}-${off + len - 1}/${obj.size}`);
    h.set("content-length", String(len));
    return new Response(obj.body, { status: 206, headers: h });
  }
  h.set("content-length", String(obj.size));
  return new Response(obj.body, { headers: h });
}

// ---------------------------------------------------------------- sign in with GitHub

async function githubStart(req, env, url) {
  const state = b64url(crypto.getRandomValues(new Uint8Array(18)));
  const next = url.searchParams.get("next") || "/";
  const to = new URL("https://github.com/login/oauth/authorize");
  to.searchParams.set("client_id", env.GITHUB_CLIENT_ID);
  to.searchParams.set("redirect_uri", `${url.origin}/auth/callback`);
  to.searchParams.set("scope", "read:user");
  to.searchParams.set("state", state);
  return redirect(to.toString(), { "set-cookie": `gf_o=${state}|${encodeURIComponent(next)}; Path=/auth; HttpOnly; Secure; SameSite=Lax; Max-Age=600` });
}

async function githubCallback(req, env, url) {
  const [state, next] = (cookie(req, "gf_o") || "").split("|");
  if (!state || state !== url.searchParams.get("state")) return html(messagePage({ title: "Sign in failed", text: "The sign-in took too long or came from elsewhere. Try again." }).html, 400);
  const tok = await (await fetch("https://github.com/login/oauth/access_token", { method: "POST", headers: { accept: "application/json", "content-type": "application/json" },
    body: JSON.stringify({ client_id: env.GITHUB_CLIENT_ID, client_secret: env.GITHUB_CLIENT_SECRET, code: url.searchParams.get("code"), redirect_uri: `${url.origin}/auth/callback` }) })).json();
  if (!tok.access_token) return html(messagePage({ title: "Sign in failed", text: "GitHub did not sign you in. Try again." }).html, 400);
  const u = await (await fetch("https://api.github.com/user", { headers: { authorization: `Bearer ${tok.access_token}`, "user-agent": "gadgetforge-community" } })).json();
  if (!u.login) return html(messagePage({ title: "Sign in failed", text: "GitHub did not say who you are. Try again." }).html, 400);
  return signedIn(env, u.login.toLowerCase(), u.name, u.avatar_url, decodeURIComponent(next || "/"));
}

async function signedIn(env, login, name, avatar, next) {
  await env.DB.prepare(`INSERT INTO makers (login, name, avatar, created) VALUES (?, ?, ?, ?)
    ON CONFLICT (login) DO UPDATE SET name = excluded.name, avatar = excluded.avatar`).bind(login, name || null, avatar || null, now()).run();
  const safeNext = /^\/[^/]/.test(next) || next === "/" ? next : "/";
  return redirect(safeNext, { "set-cookie": await sessionCookie(env, login) });
}

// ---------------------------------------------------------------- the router

export default {
  async fetch(req, env) {
    const url = new URL(req.url), p = url.pathname, m = req.method;
    env.__origin = url.origin;
    globalThis.__license = env.DATA_LICENSE;
    const dev = env.DEV_LOGIN === "1";
    try {
      // the app's API
      if (p.startsWith("/api/")) {
        if (p === "/api/listings" && m === "GET") return json({ listings: await search(env, url.searchParams.get("q"), 60) });
        const who = await maker(req, env);
        if (!who) return fail("Connect GadgetForge to your account first: sign in on the community site and make a key.", 401);
        if (p === "/api/listings" && m === "PUT") return upsertListing(env, who, await req.json());
        let r;
        if ((r = p.match(/^\/api\/listings\/(\d+)\/media\/([^/]+)$/))) return m === "PUT" ? addMedia(req, env, who, r[1], r[2]) : m === "DELETE" ? dropMedia(env, who, r[1], r[2]) : fail("", 405);
        if ((r = p.match(/^\/api\/listings\/(\d+)\/design$/)) && m === "PUT") return putDesign(req, env, who, r[1]);
        if ((r = p.match(/^\/api\/listings\/(\d+)$/)) && m === "GET") {
          const st = await restate(env, (await ownListing(env, who, r[1]) || {}).id);
          return st.listing ? json({ id: st.listing.id, status: st.listing.status, missing: st.missing }) : fail("No such project of yours.", 404);
        }
        return fail("Not found", 404);
      }
      if (p.startsWith("/media/")) return serveObject(req, env, decodeURIComponent(p.slice(7)));
      if (p === "/robots.txt") return new Response(`User-agent: *\nAllow: /\nSitemap: ${url.origin}/sitemap.xml\n`);
      if (p === "/sitemap.xml") {
        const rows = (await env.DB.prepare(`SELECT id, slug, updated FROM listings WHERE ${LISTED} ORDER BY updated DESC LIMIT 5000`).all()).results;
        return new Response(`<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>${url.origin}/</loc></url><url><loc>${url.origin}/get</loc></url>${rows.map((r) => `<url><loc>${url.origin}/p/${r.id}-${esc(r.slug)}</loc><lastmod>${new Date(r.updated * 1000).toISOString().slice(0, 10)}</lastmod></url>`).join("")}</urlset>`, { headers: { "content-type": "application/xml" } });
      }

      const you = await me(req, env);
      if (p === "/" && m === "GET") return html(homePage({ listings: await search(env, url.searchParams.get("q")), q: url.searchParams.get("q"), me: you, origin: url.origin }));
      if (p === "/get") return html(getPage({ me: you, source: env.PLUGIN_SOURCE, origin: url.origin }));
      if (p === "/signin" && m === "GET") return you ? redirect("/m/" + you.login) : html(signinPage({ dev, next: url.searchParams.get("next") }));
      if (p === "/signin" && m === "POST" && dev) {        // local testing only: no GitHub
        const f = await req.formData();
        return signedIn(env, String(f.get("login") || "").toLowerCase().replace(/[^a-z0-9-]/g, "").slice(0, 39) || "maker", null, null, String(f.get("next") || "/"));
      }
      if (p === "/auth/github") return githubStart(req, env, url);
      if (p === "/auth/callback") return githubCallback(req, env, url);
      if (p === "/signout") return redirect("/", { "set-cookie": "gf_s=; Path=/; Max-Age=0" });
      if (p === "/key") {
        if (!you) return redirect("/signin?next=/key");
        if (m === "POST") {
          if (!sameOrigin(req)) return fail("Forbidden", 403);
          const key = "gfk_" + b64url(crypto.getRandomValues(new Uint8Array(32)));
          await env.DB.prepare("UPDATE makers SET key_hash = ? WHERE login = ?").bind(await sha256(key), you.login).run();
          return html(keyPage({ me: you, key }), 200, { "cache-control": "no-store" });
        }
        return html(keyPage({ me: you }));
      }
      let r;
      if ((r = p.match(/^\/p\/(\d+)\/design\.zip$/))) {
        const l = await env.DB.prepare(`SELECT slug FROM listings WHERE id = ? AND ${LISTED}`).bind(Number(r[1])).first();
        return l ? serveObject(req, env, `d/${r[1]}/design.zip`, `${l.slug}.zip`) : new Response("Not found", { status: 404 });
      }
      if ((r = p.match(/^\/p\/(\d+)\/(star|report)$/)) && m === "POST") {
        if (!you) return redirect(`/signin?next=/p/${r[1]}`);
        if (!sameOrigin(req)) return fail("Forbidden", 403);
        const id = Number(r[1]);
        if (r[2] === "star") {
          const had = await env.DB.prepare("SELECT 1 FROM stars WHERE listing = ? AND login = ?").bind(id, you.login).first();
          await env.DB.prepare(had ? "DELETE FROM stars WHERE listing = ? AND login = ?" : "INSERT INTO stars (listing, login) VALUES (?, ?)").bind(id, you.login).run();
        } else {
          const reason = String((await req.formData()).get("reason") || "").trim().slice(0, 1000);
          if (reason) await env.DB.prepare("INSERT INTO reports (listing, login, reason, created) VALUES (?, ?, ?, ?)").bind(id, you.login, reason, now()).run();
          if (env.ADMIN_LOGIN && you.login === env.ADMIN_LOGIN.toLowerCase() && reason.toLowerCase() === "hide")
            await env.DB.prepare("UPDATE listings SET status = 'hidden' WHERE id = ?").bind(id).run();
        }
        return redirect(`/p/${id}`);
      }
      if ((r = p.match(/^\/p\/(\d+)(?:-[a-z0-9-]*)?$/))) {
        const row = await env.DB.prepare("SELECT * FROM listings WHERE id = ?").bind(Number(r[1])).first();
        const visible = row && (row.status === "listed" || (you && row.maker === you.login && row.status !== "hidden"));
        if (!visible) return html(messagePage({ title: "Not found", text: "This project is not listed.", me: you }).html, 404);
        if (p !== `/p/${row.id}-${row.slug}`) return redirect(`/p/${row.id}-${row.slug}`);
        const [l] = await withMedia(env, [row]);
        const starred = you ? !!(await env.DB.prepare("SELECT 1 FROM stars WHERE listing = ? AND login = ?").bind(l.id, you.login).first()) : false;
        const hasDesign = !!(await env.MEDIA.head(`d/${l.id}/design.zip`));
        // remixing needs the plugin's remix tool (docs/plugin-package.md); the line appears once that ships
        const remix = env.REMIX_READY === "1" ? `Remix ${url.origin}/p/${l.id}-${l.slug} with GadgetForge` : null;
        return html(projectPage({ l, me: you, origin: url.origin, starred, remix, hasDesign }));
      }
      if ((r = p.match(/^\/m\/([a-z0-9-]{1,39})$/i))) {
        const login = r[1].toLowerCase();
        const mk = await env.DB.prepare("SELECT login, name, avatar FROM makers WHERE login = ?").bind(login).first();
        if (!mk) return html(messagePage({ title: "Not found", text: "No maker by that name.", me: you }).html, 404);
        const rows = (await env.DB.prepare(`SELECT * FROM listings WHERE maker = ? AND ${LISTED} ORDER BY updated DESC`).bind(login).all()).results;
        let drafts = [];
        if (you && you.login === login) {
          const dr = (await env.DB.prepare("SELECT * FROM listings WHERE maker = ? AND status = 'draft' ORDER BY updated DESC").bind(login).all()).results;
          drafts = await Promise.all(dr.map(async (d) => ({ name: d.name, missing: await missing(env, d) })));
        }
        return html(makerPage({ maker: mk, listings: await withMedia(env, rows), drafts, me: you, origin: url.origin }));
      }
      return env.ASSETS.fetch(req);
    } catch (e) {
      console.error(e);
      return p.startsWith("/api/") ? fail("Something went wrong on the community site. Try again.", 500)
        : html(messagePage({ title: "Something went wrong", text: "The page could not be made. Try again in a moment." }).html, 500);
    }
  },
};
