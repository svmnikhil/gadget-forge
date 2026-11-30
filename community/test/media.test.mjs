// The upload rules, run with `node --test test/`.
import { test } from "node:test";
import assert from "node:assert/strict";
import { safeName, videoSeconds, tooLong } from "../src/media.js";

function mp4(seconds, version = 0, moovLast = true) {
  const box = (type, body) => { const b = new Uint8Array(8 + body.length); new DataView(b.buffer).setUint32(0, b.length); b.set([...type].map((c) => c.charCodeAt(0)), 4); b.set(body, 8); return b; };
  let body;
  if (version === 1) { body = new Uint8Array(32); const v = new DataView(body.buffer); body[0] = 1; v.setUint32(20, 1000); v.setBigUint64(24, BigInt(Math.round(seconds * 1000))); }
  else { body = new Uint8Array(20); const v = new DataView(body.buffer); v.setUint32(12, 600); v.setUint32(16, Math.round(seconds * 600)); }
  const moov = box("moov", box("mvhd", body)), ftyp = box("ftyp", new Uint8Array(8)), mdat = box("mdat", new Uint8Array(64));
  const parts = moovLast ? [ftyp, mdat, moov] : [ftyp, moov, mdat];
  const out = new Uint8Array(parts.reduce((a, p) => a + p.length, 0)); let o = 0; for (const p of parts) { out.set(p, o); o += p.length; }
  return out.buffer;
}

test("a video's length is read wherever its header sits", () => {
  assert.equal(videoSeconds(mp4(8)), 8);
  assert.equal(videoSeconds(mp4(8, 0, false)), 8);
  assert.equal(videoSeconds(mp4(9.97, 1)), 9.97);
  assert.equal(videoSeconds(new Uint8Array([0, 0, 0, 1, 106, 117, 110, 107]).buffer), null);
});

test("ten seconds, with half a second of slack, and an unreadable length is refused", () => {
  assert.equal(tooLong(10.3), false);
  assert.equal(tooLong(10.6), true);
  assert.equal(tooLong(null), true);
});

test("only photos browsers show and phone videos are taken", () => {
  assert.deepEqual(safeName("../My Build.JPG"), { name: "My-Build.JPG", kind: "photo", type: "image/jpeg" });
  assert.equal(safeName("clip.mov").kind, "video");
  assert.throws(() => safeName("photo.heic"));
  assert.throws(() => safeName("clip.webm"));
});
