"""W-e9623d89: forge/shell_layout.py packs a real forge design, and scripts/shell_layout.py writes it out.

The interface this test fixes:

  pack_design(parts, board, breadboard, catalogue, leave_out=(), clearance_mm=2.0) -> two or three packings
      parts       the 'parts' list of phase-5/design.json: dicts with ref and partId (value is ignored)
      board, breadboard   their catalogue entries, as forge.bench.load_board returns them. The board is
                  packed under ref 'U1' (forge.bench.BOARD_REF), the breadboard under ref 'BB1'.
      catalogue   {partId: entry}, as forge.tray.bench_parts() returns
      leave_out   refs not to pack (design refs, 'U1', 'BB1')
      The packings are pack()'s, except that every entry of parts, openings and service carries `ref`,
      and every entry of parts also keeps its catalogue `partId`. Two parts with the same partId are
      both placed. A part whose catalogue entry has `wiring: true` is skipped; nothing else is.
      A part with no dims, mount or access raises ValueError naming its ref and the field.

  scripts/shell_layout.py <design.json> <out folder> [--leave-out U1,BB1]
      design.json holds parts, boardId and breadboardId. Writes <out>/packings.json
      {packings: [...], refused: [{ref, partId, reason}]} and one PNG per packing in <out>. A refused part
      (one not in the catalogue included) is left out of the packings and printed by ref; exit code 0.
"""
import copy
import importlib
import itertools
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
EPS = 1e-3
FACES = ("+x", "-x", "+y", "-y", "+z", "-z")
DESIGN = [{"ref": "PSU1", "partId": "psu-5v-2a", "value": None},
          {"ref": "F1", "partId": "ptc-fuse", "value": "1.1"},
          {"ref": "LM1", "partId": "led-module-3w-white", "value": None},
          {"ref": "R1", "partId": "res-tht", "value": "220"},
          {"ref": "R2", "partId": "res-tht", "value": "10k"},
          {"ref": "Q1", "partId": "mosfet-irlz44n", "value": None},
          {"ref": "SW1", "partId": "btn-tact-6mm", "value": None}]
OPENINGS = {"PSU1": "cable", "LM1": "light_out", "SW1": "touch"}
WIRE = {"ref": "W1", "partId": "wire-jumper-kit", "value": None}


def _catalogue():
    cat = {p["partId"]: p for p in json.loads((REPO / "catalogue" / "bench.json").read_text())}
    cat["board-nano"] = json.loads((REPO / "catalogue" / "boards" / "board-nano.json").read_text())
    return copy.deepcopy(cat)


def _pack(parts, cat=None, leave_out=("U1", "BB1"), **kw):
    cat = cat or _catalogue()
    sl = importlib.import_module("forge.shell_layout")
    return sl.pack_design(copy.deepcopy(parts), cat["board-nano"], cat["bb-400"], cat, leave_out=list(leave_out), **kw)


def _overlap(a, b):
    return all(a["min"][k] < b["max"][k] - EPS and b["min"][k] < a["max"][k] - EPS for k in range(3))


def _check(packings, want, cat, openings):
    """want: {ref: partId} of exactly the parts that must be placed."""
    assert isinstance(packings, list) and 2 <= len(packings) <= 3, "two or three packings"
    assert len({p["name"] for p in packings}) == len(packings)
    for packing in packings:
        name, env = packing["name"], packing["envelope"]
        assert all(float(env[k]) > 0 for k in ("width_mm", "depth_mm", "height_mm")), f"{name}: no envelope"
        assert sorted(p["ref"] for p in packing["parts"]) == sorted(want), f"{name}: wrong parts placed"
        for p in packing["parts"]:
            assert p["partId"] == want[p["ref"]], f"{name}: {p['ref']} is not {want[p['ref']]}"
            dims = cat[p["partId"]]["dims"]
            got = sorted(float(p["max"][k]) - float(p["min"][k]) for k in range(3))
            assert got == pytest.approx(sorted([dims["d"], dims["d"], dims["l"]]), abs=EPS), f"{name}: {p['ref']} size"
        for a, b in itertools.combinations(packing["parts"], 2):
            assert not _overlap(a, b), f"{name}: {a['ref']} and {b['ref']} overlap"
        assert {o["ref"]: o["access"] for o in packing["openings"]} == openings, f"{name}: openings"
        assert all(o["face"] in FACES for o in packing["openings"])
        assert all("ref" in s for s in packing["service"])


def _refused(ref, field, *args, **kw):
    with pytest.raises(ValueError) as e:
        _pack(*args, **kw)
    assert ref in str(e.value) and field in str(e.value), f"the refusal does not name {ref} and {field}: {e.value}"


def test_the_desk_light_design_packs_by_ref_with_both_resistors():
    cat = _catalogue()
    packings = _pack(DESIGN)
    _check(packings, {p["ref"]: p["partId"] for p in DESIGN}, cat, OPENINGS)
    assert packings[0]["clearance_mm"] == pytest.approx(2.0)
    assert json.dumps(packings, sort_keys=True) == json.dumps(_pack(DESIGN), sort_keys=True)
    wide = _pack(DESIGN, clearance_mm=4.0)
    assert all(p["clearance_mm"] == pytest.approx(4.0) for p in wide)


def test_wiring_is_skipped_by_the_catalogue_mark_and_by_nothing_else():
    cat = _catalogue()
    assert cat["wire-jumper-kit"].get("wiring") is True
    want = {p["ref"]: p["partId"] for p in DESIGN}
    _check(_pack(DESIGN + [WIRE]), want, cat, OPENINGS)
    # without the mark the kit is a part like any other: it has no size, so it is refused by ref
    del cat["wire-jumper-kit"]["wiring"]
    _refused("W1", "dims", DESIGN + [WIRE], cat=cat)
    # and a part that is marked is skipped, whatever its category or name
    cat = _catalogue()
    cat["res-tht"]["wiring"] = True
    _check(_pack(DESIGN, cat=cat), {r: i for r, i in want.items() if r not in ("R1", "R2")}, cat, OPENINGS)


def test_refs_left_out_are_not_packed_and_the_rest_are():
    cat = _catalogue()
    want = {p["ref"]: p["partId"] for p in DESIGN}
    packings = _pack(DESIGN, leave_out=["U1"])
    _check(packings, dict(want, BB1="bb-400"), cat, OPENINGS)
    packings = _pack(DESIGN, leave_out=["U1", "BB1", "Q1", "SW1"])
    _check(packings, {r: i for r, i in want.items() if r not in ("Q1", "SW1")}, cat,
           {r: a for r, a in OPENINGS.items() if r != "SW1"})


def test_a_part_or_board_without_mount_is_refused_by_its_ref():
    cat = _catalogue()
    del cat["board-nano"]["mount"]
    _refused("U1", "mount", DESIGN, cat=cat, leave_out=["BB1"])
    cat = _catalogue()
    del cat["mosfet-irlz44n"]["access"]
    _refused("Q1", "access", DESIGN, cat=cat)


def test_the_script_writes_packings_and_a_picture_of_each(tmp_path):
    design = tmp_path / "design.json"
    parts = DESIGN + [WIRE, {"ref": "X9", "partId": "no-such-part", "value": None}]
    design.write_text(json.dumps({"parts": parts, "nets": [], "boardId": "board-nano", "breadboardId": "bb-400"}))
    out = tmp_path / "layout"
    run = subprocess.run([sys.executable, str(REPO / "scripts" / "shell_layout.py"), str(design), str(out),
                          "--leave-out", "U1,BB1"], cwd=REPO, capture_output=True, text=True, timeout=240)
    assert run.returncode == 0, run.stderr[-800:]
    assert "X9" in run.stdout, "the refused part is not printed"
    assert not any(p["ref"] in run.stdout.split() for p in DESIGN + [WIRE]), "a part that packed is printed as refused"
    written = json.loads((out / "packings.json").read_text())
    assert [r["ref"] for r in written["refused"]] == ["X9"]
    assert written["refused"][0]["partId"] == "no-such-part" and written["refused"][0]["reason"]
    _check(written["packings"], {p["ref"]: p["partId"] for p in DESIGN}, _catalogue(), OPENINGS)
    pictures = sorted(out.glob("*.png"))
    assert len(pictures) == len(written["packings"]), "one massing PNG per packing"
    for png in pictures:
        data = png.read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 500, f"{png.name} is not a picture"
