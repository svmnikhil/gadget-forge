// What a maker may upload, and a video's length read from the file itself (MP4 and MOV keep it in the movie
// header box, mvhd, at the start or the end of the file). The same rule as the GadgetForge app.

export const MAX_VIDEO_S = 10;
const SLACK_S = 0.5;
export const MAX_PHOTO_BYTES = 15 * 1024 * 1024;
export const MAX_VIDEO_BYTES = 50 * 1024 * 1024;   // a 10 second phone clip at 1080p is about 20 MB
export const NEED_PHOTOS = 3;
export const NEED_VIDEOS = 1;

const TYPES = { jpg: ["photo", "image/jpeg"], jpeg: ["photo", "image/jpeg"], png: ["photo", "image/png"], webp: ["photo", "image/webp"],
  mp4: ["video", "video/mp4"], m4v: ["video", "video/mp4"], mov: ["video", "video/quicktime"] };

export function safeName(name) {
  const n = String(name || "").split("/").pop().replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^[-.]+|[-.]+$/g, "").slice(0, 80);
  const ext = n.split(".").pop().toLowerCase();
  if (!n || !TYPES[ext]) throw new Error("Add a photo (JPG, PNG or WebP) or a video (MP4 or MOV).");
  return { name: n, kind: TYPES[ext][0], type: TYPES[ext][1] };
}

function* boxes(view, start, end) {
  let pos = start;
  while (pos + 8 <= end) {
    let size = view.getUint32(pos);
    const kind = String.fromCharCode(view.getUint8(pos + 4), view.getUint8(pos + 5), view.getUint8(pos + 6), view.getUint8(pos + 7));
    let body = pos + 8;
    if (size === 1) {
      if (pos + 16 > end) return;
      size = Number(view.getBigUint64(pos + 8));
      body = pos + 16;
    } else if (size === 0) size = end - pos;
    if (size < body - pos || pos + size > end) return;
    yield [kind, body, pos + size];
    pos += size;
  }
}

export function videoSeconds(buf) {
  try {
    const view = new DataView(buf);
    for (const [kind, body, stop] of boxes(view, 0, view.byteLength)) {
      if (kind !== "moov") continue;
      for (const [k, b] of boxes(view, body, stop)) {
        if (k !== "mvhd") continue;
        const v1 = view.getUint8(b) === 1;
        const scale = view.getUint32(b + (v1 ? 20 : 12));
        const length = v1 ? Number(view.getBigUint64(b + 24)) : view.getUint32(b + 16);
        return scale ? Math.round((length / scale) * 100) / 100 : null;
      }
    }
  } catch (e) { return null; }
  return null;
}

export const tooLong = (s) => s == null || s > MAX_VIDEO_S + SLACK_S;
