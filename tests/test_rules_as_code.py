"""Rules that used to be sentences in a crew member's prompt and are now measured by code. Each is general: it reads
part records, the spec and the body, never a particular gadget."""
import json

import pytest

from forge import bench, gates
from forge.gates_common import advice, settle
from test_flow import BENCH_FW, bench_design, env  # noqa: F401


def wiring_checks(design, tmp_path):
    d = tmp_path / "phase-5"
    (d / "firmware").mkdir(parents=True, exist_ok=True)
    board, bb, cat = bench.load_board(design["boardId"], design["breadboardId"])
    conn, _ = bench.place(design, board, bb, cat)
    (d / "design.json").write_text(json.dumps(design))
    (d / "connections.json").write_text(json.dumps(conn))
    (d / "firmware" / "firmware.ino").write_text(BENCH_FW)
    (d / "bom.json").write_text("[]")
    passed, out, _ = gates.gate_electrical_bench(tmp_path)
    return passed, out, {c["id"]: c for c in json.loads((d / "checks.json").read_text())["checks"]}


def with_buzzer(series=None):
    d = bench_design()
    d["parts"] += [{"ref": "BZ1", "partId": "buzzer-active-5v"}] + ([{"ref": "R2", "partId": "res-tht", "value": series}] if series else [])
    d["nets"] = [n for n in d["nets"] if n["name"] != "GND"]
    d["nets"] += [{"name": "GND", "pins": ["U1.GND", "D1.K", "SW1.2", "BZ1.-"], "purpose": "return"}]
    d["nets"] += ([{"name": "BZ_DRV", "pins": ["U1.D5", "R2.1"], "purpose": "buzzer"}, {"name": "BZ_P", "pins": ["R2.2", "BZ1.+"], "purpose": "buzzer"}]
                  if series else [{"name": "BZ_DRV", "pins": ["U1.D5", "BZ1.+"], "purpose": "buzzer"}])
    d["pin_modes"] += [{"pin": "D5", "mode": "dout", "purpose": "buzzer"}]
    return d


def test_a_load_must_get_the_voltage_its_datasheet_asks_for(tmp_path):
    """Tesla's sound skill said: a series resistor in front of a 5 V buzzer leaves it 3 V and quiet. Now measured, for
    any load or module with a rated supply."""
    _, _, c = wiring_checks(with_buzzer(), tmp_path / "a")
    assert c["supply_volts"]["ok"] and "BZ1 4." in c["supply_volts"]["detail"]          # straight from the pin: about 4.4 V
    passed, out, c = wiring_checks(with_buzzer("100"), tmp_path / "b")
    assert not c["supply_volts"]["ok"] and "BZ1 gets 2." in c["supply_volts"]["detail"] and "in series" in c["supply_volts"]["detail"]
    assert c["supply_volts"]["advisory"] and passed and "Advisory" in out               # on trial: said, not yet blocking
    assert "supply_volts" not in wiring_checks(bench_design(), tmp_path / "c")[2]        # nothing rated, nothing claimed


def test_rated_volts_reads_a_range_or_a_single_figure():
    assert bench.rated_volts({"supply": {"v": [3.3, 5.0]}}) == (3.3, 5.0)
    lo, hi = bench.rated_volts({"datasheet": {"key_constraints": {"v": 5}}})
    assert lo == pytest.approx(4.25) and hi == pytest.approx(5.5)
    assert bench.rated_volts({"datasheet": {"key_constraints": {"v": "3-5 V"}}}) == (3.0, 5.0)
    assert bench.rated_volts({"datasheet": {"key_constraints": {"vf": 2}}}) is None


def test_a_check_on_trial_is_shown_but_does_not_fail_the_gate(monkeypatch):
    from forge import gates_common
    monkeypatch.setattr(gates_common, "_gate", lambda g: {"on_trial": ["new"]})
    checks = [{"id": "old", "title": "Old", "ok": True, "detail": ""}, {"id": "new", "title": "New rule", "ok": False, "detail": "3 mm short"}]
    assert settle("any", checks) == [] and checks[1]["advisory"] and "New rule: 3 mm short" in advice(checks)
    monkeypatch.setattr(gates_common, "_gate", lambda g: {})
    checks = [{"id": "new", "title": "New rule", "ok": False, "detail": "3 mm short"}]
    assert len(settle("any", checks)) == 1 and advice(checks) == ""                     # off the list, it blocks


def test_a_landed_design_can_be_rechecked_without_touching_it(env):
    from forge import gitops, session
    from test_flow import PROMPT, bench_submission, run_to_electrical, wire_then_code
    db = env
    first = session.start(db, PROMPT, "nikhil")
    run_to_electrical(db, first["jobId"])
    assert wire_then_code(db, first["jobId"], bench_submission())["state"] == "done"
    before = gitops.git("status", "--porcelain")
    r = session.recheck(db, "nikhil", first["slug"])
    assert r["ok"] and [g["gate"] for g in r["gates"]] == ["goal_spec", "physics_calcs", "electrical_bench", "firmware_bench", "body_bench"]
    assert all(g["passed"] for g in r["gates"]), r["gates"]
    assert gitops.git("status", "--porcelain") == before                               # the design's own files are untouched
    assert not session.recheck(db, "nikhil", "no-such-idea")["ok"]
