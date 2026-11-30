"""How long a video is, read from the file itself. Phones record MP4 or MOV (both ISO media files): the length is in
the movie header box (mvhd), which may sit at the start or the end of the file. Nothing is decoded or installed."""
import struct

MAX_VIDEO_S = 10.0
SLACK_S = 0.5                 # a "10 second" clip from a phone is often 10.03 s


def _boxes(f, start, end):
    """(type, body start, body end) of each box between two offsets."""
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        head = f.read(8)
        if len(head) < 8:
            return
        size, kind = struct.unpack(">I4s", head)
        body = pos + 8
        if size == 1:
            big = f.read(8)
            if len(big) < 8:
                return
            size, body = struct.unpack(">Q", big)[0], pos + 16
        elif size == 0:
            size = end - pos
        if size < body - pos or pos + size > end:
            return
        yield kind, body, pos + size
        pos += size


def video_seconds(path):
    """The video's length in seconds, or None when the file is not an MP4 or MOV this can read."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            end = f.tell()
            for kind, body, stop in _boxes(f, 0, end):
                if kind != b"moov":
                    continue
                for k, b, _s in _boxes(f, body, stop):
                    if k != b"mvhd":
                        continue
                    f.seek(b)
                    version = f.read(1)[0]
                    f.seek(b + (20 if version == 1 else 12))
                    scale = struct.unpack(">I", f.read(4))[0]
                    length = struct.unpack(">Q" if version == 1 else ">I", f.read(8 if version == 1 else 4))[0]
                    return round(length / scale, 2) if scale else None
    except (OSError, IndexError, struct.error):
        return None
    return None


def too_long(seconds):
    return seconds is None or seconds > MAX_VIDEO_S + SLACK_S
