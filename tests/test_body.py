"""Archie's gate with the real CAD program: the design is rebuilt from its own features and the pieces held to it."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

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
        "openings": [{"for_ref": "U1 USB", "piece": "base", "size_mm": [14, 9], "why": "the cable"}],
        "how_it_goes_together": ["Drop the breadboard in.", "Plug in the cable."], "rationale": "an open tray"}))
    return tmp_path


def test_a_body_modelled_in_solidcraft_passes_and_is_rebuilt_from_its_design(tmp_path, cad):
    ok, out, files = gates_body.gate_body(handed_in(tmp_path, cad))
    checks = {c["id"]: c for c in json.loads((tmp_path / "phase-6" / "checks.json").read_text())["checks"]}
    assert ok, out
    assert checks["source"]["ok"] and "the same as the pieces" in checks["source"]["detail"]
    assert set(checks) == {"closed", "source", "bed", "holds", "hollow", "seat", "openings"}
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
