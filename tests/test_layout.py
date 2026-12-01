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


def test_the_layout_is_searched_for_the_person_and_the_reasons_are_given():
    from forge import ergo
    board, bb, cat = _bench("bb-830")
    found = ergo.options(PONG, board, bb, cat, {}, {"handheld"}, "above")
    assert found["use"]["grip"] == "two_hands" and "default" in found["use"]["from"] and found["tried"] > 500
    best = found["options"][0]
    assert len(found["options"]) == 3 and best["score"] <= found["options"][1]["score"] <= found["options"][2]["score"]
    assert set(best["controls"]) == {"up", "down"} and all(c["strain"] < ergo.OUT_OF_REACH for c in best["controls"].values())
    conn, problems = bench.place(PONG, board, bb, cat, layout={"wishes": best["moves"]})
    assert not problems and bench.collisions(conn, cat)[0] == []
    # a spec that says one thumb works both buttons all the time gets a different answer from the default
    spec = {"use": {"grip": "one_hand", "controls": [{"name": "up", "by": "right_thumb", "often": "constantly"},
                                                     {"name": "down", "by": "right_thumb", "often": "constantly"}]}}
    one = ergo.options(PONG, board, bb, cat, spec, {"handheld"}, "above")
    assert one["use"]["from"] == "the goal spec" and {c["by"] for c in one["options"][0]["controls"].values()} == {"right_thumb"}
    # Archie's own wish is held fixed while the rest is searched
    kept = ergo.options(PONG, board, bb, cat, {}, {"handheld"}, "above", fixed={"BZ1": {"to": "far_end", "half": "bottom"}})
    assert all("BZ1" not in o["moves"] and o["placed"]["BZ1"][0] == "bottom" for o in kept["options"])


def test_one_arrangement_is_judged_term_by_term():
    from forge import ergo
    use = ergo.use_model({}, {"handheld"}, ["up", "down"])
    body = ([0, 0, 0], [140, 70, 25])
    def things(up, down, screen=(70, 35), buzzer=(70, 60)):
        return [{"ref": "SW1", "kind": "press", "name": "up", "at": [*up, 25], "size": [6, 6]},
                {"ref": "SW2", "kind": "press", "name": "down", "at": [*down, 25], "size": [6, 6]},
                {"ref": "DS1", "kind": "display", "name": "DS1", "at": [*screen, 25], "size": [30, 16]},
                {"ref": "BZ1", "kind": "sound", "name": "BZ1", "at": [*buzzer, 25], "size": [12, 12]}]
    good = ergo.judge(things((115, 45), (115, 30)), body, "+z", "+y", use)
    assert good["total"] == 0 and good["why"] == [] and good["controls"]["up"]["by"] == "right_thumb"
    far = ergo.judge(things((70, 45), (70, 30), screen=(35, 35)), body, "+z", "+y", use)
    assert far["terms"]["reach"] > 2 and any("out of reach" in w for w in far["why"])
    back = ergo.judge(things((115, 30), (115, 45)), body, "+z", "+y", use)
    assert back["terms"]["meaning"] == 2 and any("reads backwards" in w for w in back["why"])
    side = ergo.judge(things((105, 35), (120, 35)), body, "+z", "+y", use)
    assert side["terms"]["meaning"] == 1 and any("has to learn" in w for w in side["why"])
    palm = ergo.judge(things((115, 45), (115, 30), buzzer=(10, 35)), body, "+z", "-x", use)
    assert palm["terms"]["sound"] == 1 and palm["terms"]["cable"] == 1 and any("muffled" in w for w in palm["why"])
    across = ergo.judge(things((30, 45), (30, 30), screen=(70, 35)), body, "+z", "+y",
                        {"grip": "two_hands", "controls": {n: {"by": "right_thumb", "often": "often"} for n in ("up", "down")}})
    assert across["terms"]["sight"] > 0 and any("crosses the screen" in w for w in across["why"])
    desk = ergo.judge(things((70, 60), (90, 10)), body, "+z", "+y", ergo.use_model({}, {"on_a_surface"}, ["up", "down"]))
    assert desk["controls"]["up"]["strain"] > 0 and desk["controls"]["down"]["strain"] == 0      # the front is easy, the back is a reach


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
    assert b["layout"]["options"] and "what_is_wrong_with_it" in b["layout"]["options"][0] and b["layout"]["use"]["grip"] == "none"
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


def test_a_button_out_of_reach_fails_and_up_must_not_be_below_down():
    from forge import ergo
    names = gates_body.button_names(PONG)
    assert names == {"SW1": "up", "SW2": "down"}
    use = ergo.use_model({}, {"handheld"}, ["up", "down"])
    body = ([0, 0, 0], [140, 70, 30])

    def problems(up, down):
        presses = [_press("SW1", up), _press("SW2", down)]
        things = [{"ref": p[0]["ref"], "kind": "press", "name": names[p[0]["ref"]], "at": list(p[1]), "size": [6, 6]} for p in presses]
        return gates_body.control_problems(presses, names, ergo.judge(things, body, "+z", "+y", use))[0]
    mid = problems([70, 35, 30], [82, 35, 30])
    assert len(mid) == 1 and "SW1 ('up')" in mid[0] and "out of reach" in mid[0]
    assert problems([115, 45, 30], [115, 30, 30]) == []
    assert "'up' sits below 'down'" in problems([115, 30, 30], [115, 45, 30])[0]
    assert "7 mm apart" in problems([115, 40, 30], [115, 33, 30])[0]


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


def test_moving_a_part_after_a_failed_body_does_not_commit_that_body(env):
    """The focus timer: body attempts failed, Archie moved a part, and the move's commit swept the failed body onto
    the branch, so the home card showed it as the design."""
    from bodyhelp import body_submission
    from forge import cards, views
    from test_flow import BENCH_FW
    db = env
    jid = session.start(db, "A desk light with a button", "nikhil")["jobId"]
    run_to_electrical(db, jid)
    assert session.submit(db, jid, "electrical_bench", bench_submission())["passed"]
    assert session.submit(db, jid, "firmware_bench", {"firmware": BENCH_FW, "rationale": "t"})["passed"]
    r = session.submit(db, jid, "body_bench", body_submission(openings=("U1 USB",)))         # no opening for the light: fails
    assert not r["passed"]
    job = session._job(db, jid)
    d = gitops.design_dir(job["createdBy"], job["ideaSlug"])
    assert not (d / "phase-6" / "body.json").exists()                                        # the failed attempt is set aside
    assert session.layout(db, jid, {"D1": {"to": "far_end"}})["moved"]
    on_branch = gitops.git("ls-tree", "-r", "--name-only", job["branch"]).split()
    assert not [p for p in on_branch if "/phase-6/" in p]                                    # and not on the branch
    assert [p for p in on_branch if p.endswith("phase-5/layout.json")]                       # the move is
    entry = next(e for e in views.overview(db, "nikhil") if e["slug"] == job["ideaSlug"])
    assert not [p for p in cards.card(db, "nikhil", entry)["pictures"] if "body.png" in p["url"]]


def test_a_failed_attempt_never_blocks_another_job_or_a_retry(env):
    """The focus timer: a failed body left its files in the shared designs folder, the next job's branch could not
    be checked out over them, and the crew asked the user to run git."""
    from bodyhelp import body_submission
    from forge import paths
    from test_flow import BENCH_FW
    db = env
    jid = session.start(db, "A desk light with a button", "nikhil")["jobId"]
    run_to_electrical(db, jid)
    assert session.submit(db, jid, "electrical_bench", bench_submission())["passed"]
    assert session.submit(db, jid, "firmware_bench", {"firmware": BENCH_FW, "rationale": "t"})["passed"]
    assert not session.submit(db, jid, "body_bench", body_submission(openings=("U1 USB",)))["passed"]
    assert gitops.git("status", "--porcelain") == ""                                           # nothing left behind
    kept = list((paths.data() / "attempts").glob("*body-bench-attempt-1-failed/**/body.json"))
    assert kept                                                                                # but nothing lost either
    other = session.start(db, "A night light that turns on in the dark", "nikhil")             # another job switches branch
    assert other["jobId"]
    # leftovers from somewhere else (a crash, an old version of this code) are moved aside, not a dead end
    job = session._job(db, jid)
    (gitops.design_dir("nikhil", other["slug"]) / "stray.txt").write_text("left behind")
    r = session.submit(db, jid, "body_bench", body_submission())
    assert r["accepted"] and r["passed"], r.get("output")
    assert gitops.git("rev-parse", "--abbrev-ref", "HEAD") in (job["branch"], "main")


def test_the_crew_is_told_never_to_hand_a_user_a_command():
    from forge import runner
    assert "never ask them to" in runner.HEADLESS_RULES and "Gadget Forge hit a problem of its own" in runner.HEADLESS_RULES


def test_carrying_on_a_stopped_first_design_keeps_the_choices_and_passed_stages(env):
    """The focus timer: the first design stopped at the body, the crew restarted it as a change, the change began from
    main where nothing existed, lost the user's grid walls, and asked the user to sort it out."""
    from bodyhelp import body_submission
    from forge import choices
    from test_flow import BENCH_FW
    db = env
    jid = session.start(db, "A desk light with a button", "nikhil")["jobId"]
    run_to_electrical(db, jid)
    assert session.submit(db, jid, "electrical_bench", bench_submission())["passed"]
    assert session.submit(db, jid, "firmware_bench", {"firmware": BENCH_FW, "rationale": "t"})["passed"]
    job = session._job(db, jid)
    picks = choices.chosen(gitops.design_dir("nikhil", job["ideaSlug"]))
    for _ in range(4):
        r = session.submit(db, jid, "body_bench", body_submission(openings=("U1 USB",)))
    assert r["state"] == "failed"
    # the crew restarts the project by its name: it is carried on, not changed
    again = session.start(db, "the same, try again", "nikhil", slug=job["ideaSlug"])
    assert again["carried_on"] and again["jobId"] == jid and again["gate"] == "body_bench"
    assert db.jobs.count_documents({"ideaSlug": job["ideaSlug"]}) == 1                        # no second job
    b = session.brief(db, jid)
    assert b["gate"] == "body_bench" and b["attempt"] == 1                                    # a fresh set of tries
    assert choices.chosen(gitops.design_dir("nikhil", job["ideaSlug"])) == picks              # the user's choices kept
    assert session.submit(db, jid, "body_bench", body_submission())["passed"]


def test_carry_on_closes_a_change_started_on_a_project_with_no_version(env):
    from test_flow import BENCH_FW  # noqa: F401
    db = env
    jid = session.start(db, "A desk light with a button", "nikhil")["jobId"]
    run_to_electrical(db, jid)
    slug = session._job(db, jid)["ideaSlug"]
    db.jobs.update_one({"_id": session._job(db, jid)["_id"]}, {"$set": {"status": "cancelled"}})
    from forge import ledger
    stray = ledger.create_job(db, slug, "a change", "nikhil", evolve=True)                    # as the old code made
    db.jobs.update_one({"_id": stray}, {"$set": {"status": "running"}})
    r = session.carry_on(db, jid)
    assert r["carried_on"] and r["closed_other_jobs"] == 1
    assert db.jobs.find_one({"_id": stray})["status"] == "cancelled" and session._job(db, jid)["status"] == "running"
    assert not session.carry_on(db, jid)["carried_on"]                                        # already running


def test_a_battery_pack_hangs_on_its_leads_and_takes_no_place_on_the_breadboard():
    """The focus timer: the code stood its 95 x 45 x 25 mm pack on the far end of the breadboard, the wall check
    looked at it there while Archie drew a bay elsewhere, and the body failed four times."""
    board, bb, cat = _bench("bb-830")
    assert all(c.get("on_leads") for c in cat.values() if c.get("category") == "power")
    design = {"parts": [{"ref": "BT1", "partId": "battery-liion-5v"}, {"ref": "SW1", "partId": "btn-tact-6mm"}], "nets": [], "pin_modes": []}
    conn, problems = bench.place(design, board, bb, cat)
    assert not problems and bench.body_rect(cat["battery-liion-5v"], "bottom", [30, 32]) is None
    full = bench.dimension(conn, cat)
    bt = next(p for p in full["parts"] if p["ref"] == "BT1")
    assert bt["on_cable"] and bt["cable"] == "its own leads"
    from forge import gates_body
    lo, hi = gates_body.contents_box(full)
    assert hi[0] <= full["breadboard"]["size_mm"][0] + 0.01                                 # not standing past the far end
