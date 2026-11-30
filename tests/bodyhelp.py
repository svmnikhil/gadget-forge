"""A printed body for tests that walk every gate: an open tray big enough for the breadboard, as Archie would hand in."""
import os
import tempfile
from pathlib import Path


def body_submission(length=170.0, width=60.0, height=30.0, wall=2.0, openings=("U1 USB", "D1 light", "SW1 button"), solid=False, board_len=82.0):
    """Write body.sc and base.stl into a fresh work folder (GF_BODY_DIR points the session at it) and return the
    design to submit. `solid=True` makes a block instead of a shell. `board_len` is the breadboard's length (82 mm for bb-400)."""
    from build123d import Box, Pos, export_stl
    work = Path(tempfile.mkdtemp(prefix="gf-test-body-"))
    os.environ["GF_BODY_DIR"] = str(work)
    shape = Box(length, width, height)
    seat = {"min_mm": [-board_len / 2, -27.3, -height / 2 + wall], "max_mm": [board_len / 2, 27.3, -height / 2 + wall + 8.5],
            "top_faces": "+z", "usb_end": "-x"}
    usb = usb_opening(seat, "bb-400" if board_len < 100 else "bb-830")
    if not solid:
        shape = shape - Pos(0, 0, wall) * Box(length - 2 * wall, width - 2 * wall, height)
        c = usb["center_mm"]
        shape = shape - Pos(-length / 2, c[1], c[2]) * Box(4 * wall, 12, 8)          # the USB socket's hole in the -x wall
    export_stl(shape, str(work / "base.stl"))
    (work / "body.sc").write_text("stand-in for a Solidcraft design; tests that rebuild use a real one")
    ops = [{"for_ref": o, "piece": "base", "size_mm": [12, 8], "why": "reach it", **(usb if o.startswith("U1") else
           {"center_mm": [0, 0, height / 2], "face": "+z"})} for o in openings]
    return {"breadboard_seat": seat,
            "source": "body.sc", "pieces": [{"name": "base", "file": "base.stl", "purpose": "holds the breadboard"}],
            "openings": ops,
            "how_it_goes_together": ["Lower the breadboard into the base.", "Plug in the USB cable."],
            "rationale": "An open tray: the build drops in from above and everything stays in reach."}


def usb_opening(seat, breadboard_id):
    """Where the board's USB socket lands in the product through `seat`: the opening that lines up with it."""
    from forge import bench
    board, bb, cat = bench.load_board("board-nano", breadboard_id)
    conn, _ = bench.place({"parts": [], "nets": [], "pin_modes": []}, board, bb, cat)
    conn = bench.dimension(conn, cat)
    point, direction = bench.to_product(conn, seat)
    ft = next(f for f in conn["features"] if f["kind"] == "usb")
    return {"center_mm": point(ft["center_mm"]), "face": direction(ft["faces"])}


def acceptance(db, jid, findings=(), verdict="accept"):
    """A complete review of the job's design: every line of the spec judged from the wiring file."""
    import json
    from forge import gitops, session
    from forge.gates_acceptance import must_account_for
    job = session._job(db, jid)
    spec = json.loads((gitops.design_dir(job["createdBy"], job["ideaSlug"]) / "phase-1" / "goalspec.json").read_text())
    return {"checked": [{"requirement": t, "met": "yes", "evidence": "phase-5/design.json", "note": "read"} for t in must_account_for(spec)],
            "findings": list(findings), "verdict": verdict, "summary": "It does what was asked."}
