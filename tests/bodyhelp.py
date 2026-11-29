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
    if not solid:
        shape = shape - Pos(0, 0, wall) * Box(length - 2 * wall, width - 2 * wall, height)
    export_stl(shape, str(work / "base.stl"))
    (work / "body.sc").write_text("stand-in for a Solidcraft design; tests that rebuild use a real one")
    return {"breadboard_seat": {"min_mm": [-board_len / 2, -27.3, -13.0], "max_mm": [board_len / 2, 27.3, -4.5], "top_faces": "+z", "usb_end": "-x"},
            "source": "body.sc", "pieces": [{"name": "base", "file": "base.stl", "purpose": "holds the breadboard"}],
            "openings": [{"for_ref": o, "piece": "base", "size_mm": [12, 8], "why": "reach it"} for o in openings],
            "how_it_goes_together": ["Lower the breadboard into the base.", "Plug in the USB cable."],
            "rationale": "An open tray: the build drops in from above and everything stays in reach."}
