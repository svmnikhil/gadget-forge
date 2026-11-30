"""Where parts sit on the breadboard: real sizes on the hole grid, no two bodies touching, controls placed for the hand,
and Archie able to move a part before shaping the body."""
import json

import numpy as np
import pytest

from forge import bench, gates_body, gitops, session
from test_flow import PHYSICS, SPEC, bench_submission, env, run_to_electrical  # noqa: F401

PONG = {"parts": [{"ref": "DS1", "partId": "oled-test"}, {"ref": "SW1", "partId": "btn-tact-6mm"}, {"ref": "SW2", "partId": "btn-tact-6mm"},
                  {"ref": "BZ1", "partId": "buzzer-active-5v"}, {"ref": "R1", "partId": "res-tht", "value": "100"}],
        "nets": [{"name": "UP", "pins": ["U1.D2", "SW1.1"]}, {"name": "DOWN", "pins": ["U1.D3", "SW2.1"]}],
        "pin_modes": [{"pin": "D2", "mode": "din_pullup", "reads": "up"}, {"pin": "D3", "mode": "din_pullup", "reads": "down"}]}
OLED = {"partId": "oled-test", "name": "1.3 inch OLED module", "fetched": True, "footprint_mm": [35.4, 33.5], "mech": {"bbox": [35.4, 33.5, 4.0]},
        "interface": {"kind": "display"}, "pins": [{"name": n, "at": [[i, "same"]]} for i, n in enumerate(("GND", "VCC", "SCL", "SDA"))]}


def _bench(bb="bb-400"):
    board, breadboard, cat = bench.load_board("board-nano", bb)
    return board, breadboard, {**cat, "oled-test": OLED}


def test_a_wide_module_and_the_parts_beside_it_do_not_share_space():
    board, bb, cat = _bench()
    conn, problems = bench.place(PONG, board, bb, cat)
    assert not problems, problems
    assert bench.collisions(conn, cat) == ([], [])
    # the screen is 14 columns long on 4 pins: nothing else may stand in the columns beside its pins on that half
    ds = next(p for p in conn["parts"] if p["ref"] == "DS1")
    under = range(ds["col"], ds["col"] + 14)
    assert not [p["ref"] for p in conn["parts"] if p["ref"] != "DS1" and p["half"] == ds["half"] and p["col"] in under]


def test_the_wiring_check_names_two_parts_that_overlap():
    board, bb, cat = _bench("bb-830")
    conn, _ = bench.place(PONG, board, bb, cat)
    bz, ds = (next(p for p in conn["parts"] if p["ref"] == r) for r in ("BZ1", "DS1"))
    row = "c" if ds["half"] == "top" else "h"
    bz["half"], bz["pins"] = ds["half"], {"+": [f"{row}{ds['col'] + 5}"], "-": [f"{row}{ds['col'] + 8}"]}     # stood on the screen
    hit, _ = bench.collisions(conn, cat)
    assert len(hit) == 1 and "DS1 and BZ1 share" in hit[0] and "mm of the breadboard" in hit[0]


def test_held_in_the_hand_the_buttons_go_to_the_far_end_and_the_buzzer_stays_out_from_under_it():
    board, bb, cat = _bench("bb-830")
    assert bench.policy({"handheld", "has_press"}) == {"press": "far_end", "knob": "far_end", "sound": "middle"}
    assert bench.policy({"on_a_surface"}) == {"sound": "far_end"}
    plain, _ = bench.place(PONG, board, bb, cat)
    held, problems = bench.place(PONG, board, bb, cat, layout={"kinds": bench.policy({"handheld"})})
    assert not problems and bench.collisions(held, cat)[0] == []
    col = lambda conn, ref: next(p["col"] for p in conn["parts"] if p["ref"] == ref)
    assert col(plain, "SW1") < 25 and col(held, "SW1") > 55 and col(held, "SW2") > 50          # 63 columns
    assert abs(col(held, "SW1") - col(held, "SW2")) * 2.54 >= 10                               # a fingertip apart
    assert 20 < col(held, "BZ1") < 50
    moved, _ = bench.place(PONG, board, bb, cat, layout={"kinds": bench.policy({"handheld"}), "wishes": {"BZ1": {"to": "far_end", "half": "bottom"}}})
    bz = next(p for p in moved["parts"] if p["ref"] == "BZ1")
    assert bz["half"] == "bottom" and bz["col"] > 50 and bz["placed_for"] == {"to": "far_end", "half": "bottom"}
    assert bench.collisions(moved, cat)[0] == []


def test_archie_moves_a_part_and_the_wiring_is_checked_again(env):
    db = env
    jid = session.start(db, "A desk light with a button", "nikhil")["jobId"]
    assert not session.layout(db, jid, {"D1": {"to": "far_end"}})["moved"]                    # not before the body gate
    run_to_electrical(db, jid)
    assert session.submit(db, jid, "electrical_bench", bench_submission())["passed"]
    from test_flow import BENCH_FW
    assert session.submit(db, jid, "firmware_bench", {"firmware": BENCH_FW, "rationale": "t"})["passed"]
    b = session.brief(db, jid)
    assert b["gate"] == "body_bench" and "Code, not Tesla" in b["layout"]["who_placed_the_parts"]
    before = {p["ref"]: p["column"] for p in b["layout"]["parts"]}
    assert not session.layout(db, jid, {"X9": {"to": "far_end"}})["moved"]
    assert not session.layout(db, jid, {"D1": {"to": "the left"}})["moved"]
    r = session.layout(db, jid, {"D1": {"to": "far_end"}})
    assert r["moved"] and r["where_things_are"]["features"]
    job = session._job(db, jid)
    ddir = gitops.design_dir(job["createdBy"], job["ideaSlug"])
    conn = json.loads((ddir / "phase-5" / "connections.json").read_text())
    d1 = next(p for p in conn["parts"] if p["ref"] == "D1")
    assert d1["col"] == 29 > before["D1"] and d1["placed_for"] == {"to": "far_end"}
    assert json.loads((ddir / "phase-5" / "layout.json").read_text()) == {"wishes": {"D1": {"to": "far_end"}}, "by": "Archie"}
    design = json.loads((ddir / "phase-5" / "design.json").read_text())
    assert {n["name"]: n["pins"] for n in design["nets"]} == {n["name"]: n["pins"] for n in conn["nets"]}     # the circuit is the same
    assert session.brief(db, jid)["attempt"] == 1                                              # a move is not an attempt


def _press(ref, at, faces="+z"):
    return ({"ref": ref, "what": "button cap", "kind": "press"}, np.array(at, float), faces)


def test_a_button_must_be_where_a_thumb_lands_and_up_must_not_be_below_down():
    lo, hi = [0, 0, 0], [100, 70, 30]
    names = gates_body.button_names(PONG)
    assert names == {"SW1": "up", "SW2": "down"}
    mid = [_press("SW1", [50, 35, 30]), _press("SW2", [62, 35, 30])]
    bad, _ = gates_body.control_problems(mid, names, lo, hi, handheld=True)
    assert len(bad) == 1 and "SW1 ('up') is 50 mm in from the nearest end" in bad[0]
    assert gates_body.control_problems(mid, names, lo, hi, handheld=False)[0] == []           # on a desk no thumb rule
    good = [_press("SW1", [80, 45, 30]), _press("SW2", [80, 30, 30])]                         # up further from the person
    assert gates_body.control_problems(good, names, lo, hi, True)[0] == []
    swapped = [_press("SW1", [80, 30, 30]), _press("SW2", [80, 45, 30])]
    assert "'up' sits below 'down'" in gates_body.control_problems(swapped, names, lo, hi, True)[0][0]
    close = [_press("SW1", [80, 40, 30]), _press("SW2", [80, 33, 30])]
    assert "7 mm apart" in gates_body.control_problems(close, names, lo, hi, True)[0][0]


def test_the_space_the_build_takes_includes_overhanging_modules_and_the_wires():
    board, bb, cat = _bench()
    conn, _ = bench.place(PONG, board, bb, cat)
    conn = bench.dimension(conn, cat)
    lo, hi = gates_body.contents_box(conn)
    L, Wd, T = conn["breadboard"]["size_mm"]
    assert hi[2] == T + gates_body.WIRES_MM and lo[0] < 0                                      # wires above, the USB socket beyond the end
    assert (lo[1] < -5 or hi[1] > Wd + 5)                                                      # the screen overhangs a long edge


def _vent_case(tmp_path, cut):
    """A closed box over a buzzer on a full-size breadboard; `cut(lid, at)` makes the opening over it."""
    from build123d import Box, Pos, export_stl
    board, bb, cat = bench.load_board("board-nano", "bb-830")
    design = {"boardId": "board-nano", "breadboardId": "bb-830", "parts": [{"ref": "BZ1", "partId": "buzzer-active-5v"}], "nets": [], "pin_modes": []}
    conn, _ = bench.place(design, board, bb, cat)
    seat = {"min_mm": [-82.55, -27.3, 2.0], "max_mm": [82.55, 27.3, 10.5], "top_faces": "+z", "usb_end": "-x"}
    full = bench.dimension(json.loads(json.dumps(conn)), cat)
    point, _ = bench.to_product(full, seat)
    bz = point(next(f for f in full["features"] if f["ref"] == "BZ1")["center_mm"])
    usb = point(next(f for f in full["features"] if f["kind"] == "usb")["center_mm"])
    d = tmp_path / "idea"
    (d / "phase-5").mkdir(parents=True, exist_ok=True)
    (d / "phase-6").mkdir(exist_ok=True)
    (d / "phase-5" / "design.json").write_text(json.dumps(design))
    (d / "phase-5" / "connections.json").write_text(json.dumps(conn))
    walls = Pos(0, 0, 15) * Box(174, 62, 30) - Pos(0, 0, 17) * Box(170, 58, 30)
    lid = cut(Pos(0, 0, 29) * Box(174, 62, 2), bz)
    export_stl((walls + lid) - Pos(-87, usb[1], usb[2]) * Box(8, 12, 8), str(d / "phase-6" / "shell.stl"))
    (d / "phase-6" / "body.json").write_text(json.dumps({"breadboard_seat": seat, "source": "body.sc",
        "pieces": [{"name": "shell", "file": "shell.stl", "purpose": "the body"}],
        "openings": [{"for_ref": "U1 USB", "piece": "shell", "size_mm": [12, 8], "face": "-x", "why": "cable"}],
        "how_it_goes_together": ["a", "b"], "rationale": "r"}))
    (d / "phase-6" / "body.sc").write_text("x")
    gates_body.gate_body(d)
    return next(c for c in json.loads((d / "phase-6" / "checks.json").read_text())["checks"] if c["id"] == "anchors")


def test_a_buzzer_is_hidden_behind_a_vent_not_sealed_in_and_not_on_show(tmp_path):
    from build123d import Box, Pos
    sealed = _vent_case(tmp_path / "a", lambda lid, at: lid)
    assert not sealed["ok"] and "BZ1 buzzer is sealed in" in sealed["detail"]
    shown = _vent_case(tmp_path / "b", lambda lid, at: lid - Pos(at[0], at[1], 29) * Box(14, 14, 6))
    assert not shown["ok"] and "BZ1 buzzer is on show" in shown["detail"] and "heard, not seen" in shown["detail"]

    def slots(lid, at):
        for dx in (-3, 0, 3):
            lid = lid - Pos(at[0] + dx, at[1], 29) * Box(1.2, 9, 6)
        return lid
    vented = _vent_case(tmp_path / "c", slots)
    assert vented["ok"] and "behind a vent" in vented["detail"], vented
