"""Archie's gate with the real CAD program: the design is rebuilt from its own features and the pieces held to it."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from bodyhelp import usb_opening
from forge import gates_body, solidcraft

DATA = Path(__file__).parent / "data"
WIRING = {"boardId": "board-nano", "breadboardId": "bb-830", "parts": [], "nets": [], "pin_modes": []}


@pytest.fixture
def cad(monkeypatch):
    monkeypatch.delenv("GF_CAD_OFF", raising=False)
    if not solidcraft.cli():
        pytest.skip("Solidcraft is not installed here")
    return solidcraft.cli()


def handed_in(tmp_path, cad):
    """A design folder holding a wiring and a body modelled by Solidcraft from tests/data/tray.json."""
    p6 = tmp_path / "phase-6"
    p6.mkdir(parents=True)
    (tmp_path / "phase-5").mkdir()
    (tmp_path / "phase-5" / "design.json").write_text(json.dumps(WIRING))
    r = subprocess.run([cad, "run", str(DATA / "tray.json"), "--save", str(p6 / "body.sc"), "--out", str(p6 / "base.stl"), "--quiet"],
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr
    (p6 / "body.json").write_text(json.dumps({
        "breadboard_seat": {"min_mm": [2.4, 2.7, 2.0], "max_mm": [167.5, 57.3, 10.5], "top_faces": "+z", "usb_end": "-x"},
        "source": "body.sc", "pieces": [{"name": "base", "file": "base.stl", "purpose": "holds the breadboard"}],
        "openings": [{"for_ref": "U1 USB", "piece": "base", "size_mm": [14, 9], "why": "the cable",
                      **usb_opening({"min_mm": [2.4, 2.7, 2.0], "max_mm": [167.5, 57.3, 10.5], "top_faces": "+z", "usb_end": "-x"}, "bb-830")}],
        "how_it_goes_together": ["Drop the breadboard in.", "Plug in the cable."], "rationale": "an open tray"}))
    return tmp_path


def test_a_body_modelled_in_solidcraft_passes_and_is_rebuilt_from_its_design(tmp_path, cad):
    ok, out, files = gates_body.gate_body(handed_in(tmp_path, cad))
    checks = {c["id"]: c for c in json.loads((tmp_path / "phase-6" / "checks.json").read_text())["checks"]}
    assert ok, out
    assert checks["source"]["ok"] and "the same as the pieces" in checks["source"]["detail"]
    assert set(checks) == {"closed", "source", "bed", "holds", "hollow", "seat", "room", "anchors", "openings"}
    assert "needs a real print" in out


def test_a_mesh_that_does_not_come_from_the_design_is_refused(tmp_path, cad):
    d = handed_in(tmp_path, cad)
    from build123d import Box, export_stl
    export_stl(Box(170, 60, 30) - Box(160, 50, 30), str(d / "phase-6" / "base.stl"))     # a different, thicker shell
    ok, out, _ = gates_body.gate_body(d)
    assert not ok and "The pieces come from the saved design" in out


def test_solidcraft_can_draw_a_picture_of_a_saved_design(tmp_path, cad):
    d = handed_in(tmp_path, cad)
    png = d / "phase-6" / "body.png"
    assert solidcraft.picture(d / "phase-6" / "body.sc", png) and png.read_bytes()[:4] == b"\x89PNG"


def test_the_selftest_models_and_measures_a_box(cad):
    r = solidcraft.smoke()
    assert r["ok"] and r["volume_mm3"] == 6000.0


def test_archie_gets_the_cad_tools_in_one_folder_and_nobody_else_does(tmp_path, monkeypatch):
    from forge import runner
    monkeypatch.delenv("GF_CAD_OFF", raising=False)
    monkeypatch.setattr(solidcraft, "cli", lambda: "/somewhere/solidcraft")
    monkeypatch.setattr(runner, "RUNS", tmp_path)
    cfg = json.loads(runner.mcp_config("run1", "demo").read_text())["mcpServers"]
    args = cfg["solidcraft"]["args"]
    assert args[:3] == ["mcp", "--headless", "--require-allow-path"] and args[args.index("--allow-path") + 1] == str(tmp_path / "run1" / "body")
    assert "--allow-any-path" not in args
    crew = runner.command("hi", tmp_path / "m.json", claude="claude")
    assert "mcp__solidcraft__batch" in crew[crew.index("--allowedTools") + 1]
    reader = runner.reader_command("find a part", tmp_path / "m.json", claude="claude")
    assert "mcp__solidcraft__batch" in reader[reader.index("--disallowedTools") + 1]
    assert "solidcraft" not in json.loads(runner.empty_mcp_config("run2").read_text())["mcpServers"]


def test_only_file_names_from_the_work_folder_are_taken(tmp_path, monkeypatch):
    from forge import session
    monkeypatch.setenv("GF_BODY_DIR", str(tmp_path / "work"))
    (tmp_path / "work").mkdir()
    design = session.BodyDesign.model_validate({
        "breadboard_seat": {"min_mm": [0, 0, 0], "max_mm": [165, 55, 9], "top_faces": "+z", "usb_end": "-x"},
        "source": "../../.env", "pieces": [{"name": "a", "file": "a.stl", "purpose": "x"}], "openings": [],
        "how_it_goes_together": ["one", "two"], "rationale": "r"})
    with pytest.raises(ValueError, match="must be a file name"):
        session._write_body(design, tmp_path / "idea", lambda *a, **k: None, {"createdBy": "demo"}, None)


def test_a_seat_of_the_wrong_size_or_outside_the_body_is_refused(tmp_path, cad):
    d = handed_in(tmp_path, cad)
    f = d / "phase-6" / "body.json"
    decl = json.loads(f.read_text())
    decl["breadboard_seat"]["max_mm"] = [120.0, 57.3, 10.5]
    f.write_text(json.dumps(decl))
    ok, out, _ = gates_body.gate_body(d)
    assert not ok and "the seat's length is 117.6 mm" in out
    decl["breadboard_seat"] = {"min_mm": [2.4, 2.7, 40.0], "max_mm": [167.5, 57.3, 48.5], "top_faces": "+z", "usb_end": "-x"}
    f.write_text(json.dumps(decl))
    ok, out, _ = gates_body.gate_body(d)
    assert not ok and "reaches outside the body" in out


# ---- anchors: judged on the mesh, through the seat ------------------------------------------------------------------
def _with_module(monkeypatch, tmp_path, feature, half_hint="top"):
    """A wiring with one fetched display module that has a feature, placed by the real placer."""
    from forge import bench, parts
    from test_parts import OLED
    rec = parts.PartRecord.model_validate({**OLED, **({"feature": feature} if feature else {})})
    part = parts.to_part(rec)
    monkeypatch.setattr(parts, "load_fetched", lambda: {part["partId"]: part})
    board, bb, cat = bench.load_board("board-nano", "bb-830")
    design = {"parts": [{"ref": "DS1", "partId": part["partId"]}], "nets": [], "pin_modes": []}
    conn, _ = bench.place(design, board, bb, cat)
    return bench.dimension(conn, cat), part


def test_a_modules_pins_follow_one_order_and_its_screen_lands_where_its_drawing_says(monkeypatch, tmp_path):
    conn, part = _with_module(monkeypatch, tmp_path, {"what": "lit area", "size_mm": [22, 11], "offset_mm": [5, 13],
                                                      "source": "drawing", "source_url": "https://example.org/d.pdf"})
    p = conn["parts"][0]
    first = list(p["pins"])[0]
    from forge.bench import hole_mm
    xs = [hole_mm(h)[0] for hs in p["pins"].values() for h in hs]
    assert p["half"] == "top" and p["extends"] == "-y" and p["pin1_mm"][0] == min(xs) + conn["breadboard"]["hole_margin_mm"][0]
    ft = next(f for f in conn["features"] if f["ref"] == "DS1")
    assert ft["center_mm"][0] == round(p["pin1_mm"][0] + 5, 2) and ft["center_mm"][1] == round(p["pin1_mm"][1] - 13, 2)
    assert first and all(h.startswith("c") for hs in p["pins"].values() for h in hs)


def test_a_covered_screen_fails_and_an_open_one_passes(monkeypatch, tmp_path):
    import trimesh
    from build123d import Box, Pos, export_stl
    from forge import bench
    conn, part = _with_module(monkeypatch, tmp_path, {"what": "lit area", "size_mm": [22, 11], "offset_mm": [5, 13],
                                                      "source": "drawing", "source_url": "https://example.org/d.pdf"})
    d = tmp_path / "idea"
    (d / "phase-5").mkdir(parents=True)
    (d / "phase-6").mkdir()
    (d / "phase-5" / "design.json").write_text(json.dumps({"boardId": "board-nano", "breadboardId": "bb-830",
                                                           "parts": [{"ref": "DS1", "partId": part["partId"]}], "nets": [], "pin_modes": []}))
    (d / "phase-5" / "connections.json").write_text(json.dumps({k: v for k, v in conn.items() if k not in ("features", "frame")}))
    seat = {"min_mm": [-82.55, -27.3, 2.0], "max_mm": [82.55, 27.3, 10.5], "top_faces": "+z", "usb_end": "-x"}
    point, direction = bench.to_product(conn, seat)
    screen = point(next(f for f in conn["features"] if f["ref"] == "DS1")["center_mm"])
    usb = point(next(f for f in conn["features"] if f["kind"] == "usb")["center_mm"])

    def body(window, size=(26, 15), towards_person=0.0):
        shape = Pos(0, 4, 15) * Box(174, 84, 30) - Pos(0, 4, 17) * Box(170, 80, 30)        # an open box with room for the module's overhang, then a lid
        shape = shape - Pos(-87, usb[1], usb[2]) * Box(8, 12, 8)
        lid = Pos(0, 4, 31) * Box(174, 84, 2)
        if window:
            lid = lid - Pos(screen[0], screen[1] - towards_person / 2, 31) * Box(size[0], size[1] + towards_person, 6)
        export_stl(shape + lid, str(d / "phase-6" / "shell.stl"))
        (d / "phase-6" / "body.json").write_text(json.dumps({
            "breadboard_seat": seat, "source": "body.sc", "pieces": [{"name": "shell", "file": "shell.stl", "purpose": "x"}],
            "openings": [{"for_ref": "DS1", "piece": "shell", "size_mm": [26, 15], "face": "+z", "why": "see it"},
                         {"for_ref": "U1 USB", "piece": "shell", "size_mm": [12, 8], "face": "-x", "why": "cable"}],
            "how_it_goes_together": ["a", "b"], "rationale": "r"}))
        (d / "phase-6" / "body.sc").write_text("x")
        ok, out, _ = gates_body.gate_body(d)
        return {c["id"]: c for c in json.loads((d / "phase-6" / "checks.json").read_text())["checks"]}

    shut = body(window=False)
    assert not shut["anchors"]["ok"] and "DS1 lit area is covered" in shut["anchors"]["detail"]
    opened = body(window=True)
    assert opened["anchors"]["ok"] and "DS1 lit area" in opened["anchors"]["detail"], opened["anchors"]
    assert opened["room"]["ok"], opened["room"]

    # square on is not where anyone looks from. The screen sits well below this lid, and the window is barely
    # larger than the lit area: off square, the window's own wall hides the edges
    assert not opened["sight"]["ok"] and "hidden by the body" in opened["sight"]["detail"] and "15 degrees off square" in opened["sight"]["detail"]
    assert body(window=True, size=(36, 24))["sight"]["ok"]
    # on a desk, glanced down at: the eyes are in front and above, so the window must open towards the person
    from forge import choices
    monkeypatch.setattr(choices, "setting", lambda d, k: {"seen_from": "above"}.get(k))
    desk = body(window=True, size=(36, 24))
    assert not desk["sight"]["ok"] and "in front and 60 degrees above level" in desk["sight"]["detail"]
    assert body(window=True, size=(26, 15), towards_person=10)["sight"]["ok"]
    # and a screen lying flat cannot be read by someone looking at it from the front
    monkeypatch.setattr(choices, "setting", lambda d, k: {"seen_from": "front"}.get(k))
    assert "faces" in body(window=True, size=(60, 60))["anchors"]["detail"]


def test_a_module_poking_out_of_the_body_fails(monkeypatch, tmp_path):
    from build123d import Box, Pos, export_stl
    from forge import bench
    conn, part = _with_module(monkeypatch, tmp_path, None)
    d = tmp_path / "idea"
    (d / "phase-5").mkdir(parents=True)
    (d / "phase-6").mkdir()
    (d / "phase-5" / "design.json").write_text(json.dumps({"boardId": "board-nano", "breadboardId": "bb-830",
                                                           "parts": [{"ref": "DS1", "partId": part["partId"]}], "nets": [], "pin_modes": []}))
    (d / "phase-5" / "connections.json").write_text(json.dumps({k: v for k, v in conn.items() if k not in ("features", "frame")}))
    seat = {"min_mm": [-82.55, -27.3, 2.0], "max_mm": [82.55, 27.3, 10.5], "top_faces": "+z", "usb_end": "-x"}
    export_stl(Pos(0, 0, 15) * Box(174, 62, 30) - Pos(0, 0, 17) * Box(170, 58, 30), str(d / "phase-6" / "shell.stl"))
    (d / "phase-6" / "body.json").write_text(json.dumps({"breadboard_seat": seat, "source": "body.sc",
        "pieces": [{"name": "shell", "file": "shell.stl", "purpose": "x"}], "openings": [], "how_it_goes_together": ["a", "b"], "rationale": "r"}))
    (d / "phase-6" / "body.sc").write_text("x")
    gates_body.gate_body(d)
    room = next(c for c in json.loads((d / "phase-6" / "checks.json").read_text())["checks"] if c["id"] == "room")
    assert not room["ok"] and "DS1 reaches outside the body" in room["detail"]
    assert "not published" not in room["detail"]


def test_a_button_must_be_in_reach_of_a_finger_or_have_a_printed_cap(tmp_path):
    from build123d import Box, Cylinder, Pos, export_stl
    from forge import bench
    board, bb, cat = bench.load_board("board-nano", "bb-830")
    design = {"boardId": "board-nano", "breadboardId": "bb-830", "parts": [{"ref": "SW1", "partId": "btn-tact-6mm"}],
              "nets": [], "pin_modes": []}
    conn, _ = bench.place(design, board, bb, cat)
    seat = {"min_mm": [-82.55, -27.3, 2.0], "max_mm": [82.55, 27.3, 10.5], "top_faces": "+z", "usb_end": "-x"}
    full = bench.dimension(json.loads(json.dumps(conn)), cat)
    point, direction = bench.to_product(full, seat)
    cap = point(next(f for f in full["features"] if f["ref"] == "SW1")["center_mm"])
    usb = point(next(f for f in full["features"] if f["kind"] == "usb")["center_mm"])

    def gate(lid_top, with_cap=False, island=None):
        d = tmp_path / f"idea-{lid_top}-{with_cap}-{island}"
        (d / "phase-5").mkdir(parents=True)
        (d / "phase-6").mkdir()
        (d / "phase-5" / "design.json").write_text(json.dumps(design))
        (d / "phase-5" / "connections.json").write_text(json.dumps(conn))
        walls = Pos(0, 0, lid_top / 2) * Box(174, 62, lid_top) - Pos(0, 0, lid_top / 2 + 2) * Box(170, 58, lid_top)
        if island:                         # open-topped walls, and a small raised plate around the button with its hole
            lid = (Pos(cap[0], cap[1], island - 1) * Box(20, 20, 2)) - Pos(cap[0], cap[1], island - 1) * Box(9, 9, 4)
        else:
            lid = (Pos(0, 0, lid_top - 1) * Box(174, 62, 2)) - Pos(cap[0], cap[1], lid_top - 1) * Box(9, 9, 4)
        body = (walls + lid) - Pos(-87, usb[1], usb[2]) * Box(8, 12, 8)
        export_stl(body, str(d / "phase-6" / "shell.stl"))
        pieces = [{"name": "shell", "file": "shell.stl", "purpose": "the body"}]
        if with_cap:
            h = lid_top - cap[2] - 0.1
            export_stl(Pos(cap[0], cap[1], cap[2] + 0.1 + h / 2) * Cylinder(3.5, h), str(d / "phase-6" / "cap.stl"))
            pieces.append({"name": "cap", "file": "cap.stl", "purpose": "button cap that rests on SW1"})
        (d / "phase-6" / "body.json").write_text(json.dumps({"breadboard_seat": seat, "source": "body.sc", "pieces": pieces,
            "openings": [{"for_ref": "SW1", "piece": "shell", "size_mm": [9, 9], "face": "+z", "why": "press it"},
                         {"for_ref": "U1 USB", "piece": "shell", "size_mm": [12, 8], "face": "-x", "why": "cable"}],
            "how_it_goes_together": ["a", "b"], "rationale": "r"}))
        (d / "phase-6" / "body.sc").write_text("x")
        gates_body.gate_body(d)
        return next(c for c in json.loads((d / "phase-6" / "checks.json").read_text())["checks"] if c["id"] == "anchors")

    deep = gate(30)
    assert not deep["ok"] and "a finger cannot press SW1" in deep["detail"] and "below the outer surface" in deep["detail"]
    near = gate(30, island=round(cap[2] + 1.5, 1))
    assert near["ok"], near
    capped = gate(30, with_cap=True)
    assert capped["ok"], capped


def _walls(tmp_path, wall, lid):
    """A box over a bare breadboard with the given lid and side cut-outs, judged as the wall type the user chose."""
    import json
    from build123d import Box, Pos, export_stl
    from forge import bench, choices, gates_body
    board, bb, cat = bench.load_board("board-nano", "bb-830")
    design = {"boardId": "board-nano", "breadboardId": "bb-830", "parts": [], "nets": [], "pin_modes": []}
    conn, _ = bench.place(design, board, bb, cat)
    seat = {"min_mm": [-82.55, -27.3, 2.0], "max_mm": [82.55, 27.3, 10.5], "top_faces": "+z", "usb_end": "-x"}
    full = bench.dimension(json.loads(json.dumps(conn)), cat)
    point, _ = bench.to_product(full, seat)
    usb = point(next(f for f in full["features"] if f["kind"] == "usb")["center_mm"])
    d = tmp_path / wall / "idea"
    for sub in ("phase-0", "phase-5", "phase-6"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    offered = choices.with_standard({"decisions": []})
    (d / "phase-0" / "choices.json").write_text(json.dumps(offered))
    (d / "phase-0" / "picks.json").write_text(json.dumps({"picks": {"wall": wall}, "by": "t", "defaulted": []}))
    (d / "phase-5" / "design.json").write_text(json.dumps(design))
    (d / "phase-5" / "connections.json").write_text(json.dumps(conn))
    shape = Pos(0, 0, 16) * Box(180, 64, 32) - Pos(0, 0, 18) * Box(176, 60, 32)       # an open tray, floor 2 mm
    shape = lid(shape) - Pos(-90, usb[1], usb[2]) * Box(8, 12, 8)
    export_stl(shape, str(d / "phase-6" / "shell.stl"))
    (d / "phase-6" / "body.json").write_text(json.dumps({"breadboard_seat": seat, "source": "body.sc",
        "pieces": [{"name": "shell", "file": "shell.stl", "purpose": "the body"}],
        "openings": [{"for_ref": "U1 USB", "piece": "shell", "size_mm": [12, 8], "face": "-x", "why": "cable"}],
        "how_it_goes_together": ["a", "b"], "rationale": "r"}))
    (d / "phase-6" / "body.sc").write_text("x")
    gates_body.gate_body(d)
    return next(c for c in json.loads((d / "phase-6" / "checks.json").read_text())["checks"] if c["id"] == "wall")


@pytest.mark.walls
def test_the_walls_are_measured_against_the_kind_the_user_chose(tmp_path):
    from build123d import Box, Pos
    closed = lambda s: s + Pos(0, 0, 33) * Box(180, 64, 2)

    def lattice(s):
        s = closed(s)
        for x in range(-80, 81, 8):                                                     # slots through the lid and both long walls
            s = s - Pos(x, 0, 33) * Box(4, 52, 6) - Pos(x, 0, 21) * Box(4, 80, 14)
        return s

    def frame(s):
        s = closed(s) - Pos(0, 0, 33) * Box(168, 52, 6)                                 # a rim where the lid was
        return s - Pos(0, 0, 18) * Box(168, 80, 26) - Pos(0, 0, 18) * Box(200, 48, 26)  # posts at the corners, rails top and bottom

    assert _walls(tmp_path / "a", "solid", closed)["ok"]
    tray = _walls(tmp_path / "b", "solid", lambda s: s)
    assert not tray["ok"] and "the user chose solid walls" in tray["detail"] and "the top shows more" in tray["detail"] and "top 100%" in tray["detail"]
    grid = _walls(tmp_path / "c", "grid", lattice)
    assert grid["ok"] and "grid walls" in grid["detail"], grid
    assert not _walls(tmp_path / "d", "grid", closed)["ok"]                             # asked for a lattice, given a closed box
    assert "Make the walls a lattice" in _walls(tmp_path / "e", "grid", closed)["detail"]
    bare = _walls(tmp_path / "f", "frame", frame)
    assert bare["ok"] and "a frame only" in bare["detail"], bare
    assert not _walls(tmp_path / "g", "frame", lattice)["ok"]


@pytest.mark.walls
def test_the_opening_in_front_of_something_a_person_uses_is_not_counted_as_lattice():
    import numpy as np
    import trimesh
    from forge import gates_body
    conn = {"breadboard": {"size_mm": [100, 50, 9]}, "parts": [],
            "features": [{"ref": "DS1", "kind": "display", "faces": "+z", "center_mm": [50, 25, 20], "size_mm": [40, 30]}]}
    ident = lambda p: [float(v) for v in p]
    up = lambda f: f
    import tempfile
    from build123d import Box, Pos, export_stl
    with tempfile.TemporaryDirectory() as t:
        export_stl(Pos(50, 25, 40) * Box(110, 60, 2) - Pos(50, 25, 40) * Box(44, 34, 6), f"{t}/lid.stl")
        body = trimesh.load(f"{t}/lid.stl", force="mesh")
    lo, hi = [-5, -5, 0], [105, 55, 41]
    plain = gates_body.build_shows(body, conn, ident, lo, hi)
    fair = gates_body.build_shows(body, conn, ident, lo, hi, used=gates_body.used_openings(conn, ident, up))
    assert plain["top"] > 0.2 and fair["top"] < 0.05                # the window was most of what showed


def _pack_case(tmp_path, bays):
    """A closed hollow box over a full-size breadboard and a battery pack on its leads."""
    import json
    from build123d import Box, Pos, export_stl
    from forge import bench, gates_body
    board, bb, cat = bench.load_board("board-nano", "bb-830")
    design = {"boardId": "board-nano", "breadboardId": "bb-830", "parts": [{"ref": "BT1", "partId": "battery-liion-5v"}], "nets": [], "pin_modes": []}
    conn, _ = bench.place(design, board, bb, cat)
    seat = {"min_mm": [-82.55, -27.3, 2.0], "max_mm": [82.55, 27.3, 10.5], "top_faces": "+z", "usb_end": "-x"}
    full = bench.dimension(json.loads(json.dumps(conn)), cat)
    point, _ = bench.to_product(full, seat)
    usb = point(next(f for f in full["features"] if f["kind"] == "usb")["center_mm"])
    d = tmp_path / "idea"
    for sub in ("phase-5", "phase-6"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    (d / "phase-5" / "design.json").write_text(json.dumps(design))
    (d / "phase-5" / "connections.json").write_text(json.dumps(conn))
    shape = Pos(0, 25, 30) * Box(180, 120, 60) - Pos(0, 25, 31) * Box(176, 116, 60) + Pos(0, 25, 59) * Box(180, 120, 2)
    export_stl(shape - Pos(-90, usb[1], usb[2]) * Box(8, 12, 8), str(d / "phase-6" / "shell.stl"))
    (d / "phase-6" / "body.json").write_text(json.dumps({"breadboard_seat": seat, "source": "body.sc", "bays": bays,
        "pieces": [{"name": "shell", "file": "shell.stl", "purpose": "the body"}],
        "openings": [{"for_ref": "U1 USB", "piece": "shell", "size_mm": [12, 8], "face": "-x", "why": "cable"}],
        "how_it_goes_together": ["a", "b"], "rationale": "r"}))
    (d / "phase-6" / "body.sc").write_text("x")
    gates_body.gate_body(d)
    return next(c for c in json.loads((d / "phase-6" / "checks.json").read_text())["checks"] if c["id"] == "room")


def test_a_battery_pack_needs_a_bay_of_its_size_inside_the_body(tmp_path):
    """The focus timer's pack was drawn outside the body: nothing recorded where the body holds a part on its leads."""
    none = _pack_case(tmp_path / "a", [])
    assert not none["ok"] and "BT1" in none["detail"] and "no bay" in none["detail"]
    small = _pack_case(tmp_path / "b", [{"ref": "BT1", "min_mm": [-50, 40, 3], "max_mm": [0, 70, 20]}])
    assert not small["ok"] and "the part is 25 x 45 x 95 mm" in small["detail"]
    outside = _pack_case(tmp_path / "c", [{"ref": "BT1", "min_mm": [-50, 75, 3], "max_mm": [50, 125, 30]}])
    assert not outside["ok"] and "reaches outside the body" in outside["detail"]
    good = _pack_case(tmp_path / "d", [{"ref": "BT1", "min_mm": [-50, 36, 3], "max_mm": [50, 82, 30]}])
    assert good["ok"], good["detail"]
