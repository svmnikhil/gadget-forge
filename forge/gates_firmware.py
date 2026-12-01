"""The firmware gate: Linus's. Gates are code. The model never grades itself. Returns (passed, output, input_paths).

The wiring was verified at the gate before this one. Here the sketch must use that wiring's pins, compile for
the board, and do what every acceptance scenario says on a simulated microcontroller. A tool that is not
installed is recorded as not checked; it never counts as a pass of that check.
"""
import json
from pathlib import Path

from .gates_common import advice, settle


def gate_firmware_bench(design_dir):
    from . import bench
    from . import firmware as fwmod
    d = Path(design_dir) / "phase-5"
    sketch_file, design_file = d / "firmware" / "firmware.ino", d / "design.json"
    out_file = d / "firmware" / "checks.json"
    behfile = Path(design_dir) / "phase-3" / "behaviour.json"
    files = [sketch_file, design_file, behfile]
    if not design_file.exists():
        return False, "there is no verified wiring to write firmware for (missing design.json)", files
    if not sketch_file.exists():
        return False, "missing firmware.ino", files
    design = json.loads(design_file.read_text())
    firmware = sketch_file.read_text()
    behaviour = fwmod.as_readings(json.loads(behfile.read_text()) if behfile.exists() else [])
    board, _breadboard, cat = bench.load_board(design.get("boardId", "board-nano"), design.get("breadboardId", "bb-830"))

    checks, not_checked, note, shots = [bench.firmware_check(design, firmware, board)], [], "", []
    if checks[0]["ok"]:
        modes = design.get("pin_modes", [])
        buttons = {p["reads"]: p["pin"] for p in modes if p["mode"] == "din_pullup" and p.get("reads") and p["reads"] != "sound"}
        sound = next((p["pin"] for p in modes if p.get("reads") == "sound"), None)
        btn = next((p["pin"] for p in modes if p["mode"] == "din_pullup" and not p.get("reads")), None) or \
            (next(iter(buttons.values())) if len(buttons) == 1 else None)
        led = next((p["pin"] for p in modes if p["mode"] in ("dout", "pwm")), None)
        sense, assumed = {}, []
        for m in modes:
            if m.get("reads") and m["mode"] == "adc":
                if m.get("volts_at_0") is None or m.get("volts_at_1") is None:
                    assumed.append(m["reads"])
                    sense[m["reads"]] = {"pin": m["pin"], "v0": 0.0, "v1": float(board["logic_v"])}
                else:
                    sense[m["reads"]] = {"pin": m["pin"], "v0": float(m["volts_at_0"]), "v1": float(m["volts_at_1"])}
        shows = [cat.get(p["partId"]) or {} for p in design.get("parts", [])
                 if ((cat.get(p["partId"]) or {}).get("interface") or {}).get("kind") == "display"]
        on_i2c = lambda c: any(pin.get("fn") == "i2c_sda" or "SDA" in str(pin.get("role", "")) for pin in c.get("pins", []))
        display = any(on_i2c(c) for c in shows)
        if shows and not display:
            not_checked.append("what the display shows: it is not on the I2C bus, and the simulator watches only I2C displays")
        can_drive = (btn and led) or sense or display or buttons or sound
        if fwmod.compile_hint():
            not_checked.append(f"firmware not compiled: {fwmod.compile_hint()}")
            note = "Not compiled or run (toolchain not installed)."
        else:
            hexf, log = fwmod.compile_sketch(firmware)
            if hexf is None:
                checks.append({"id": "fw_compile", "title": "The sketch compiles for the board", "ok": False, "detail": log[-600:]})
            else:
                checks.append({"id": "fw_compile", "title": "The sketch compiles for the board", "ok": True, "detail": log[:200]})
                if not behaviour or not can_drive:
                    not_checked.append("behaviour not simulated: no scenarios, or nothing the simulator can drive or watch")
                    note = "Compiles; behaviour not simulated."
                elif fwmod.sim_hint():
                    not_checked.append(f"behaviour not simulated: {fwmod.sim_hint()}")
                    note = "Compiles; simulator not installed."
                else:
                    screens = d / "firmware" / "screens"
                    if screens.exists():
                        for old_png in screens.glob("*.png"):
                            old_png.unlink()
                    res, slog = fwmod.simulate(hexf, behaviour, btn, led, sense, display, screens=screens if display else None,
                                               buttons=buttons, sound=sound)
                    if assumed:
                        not_checked.append(f"the sensor's real voltages ({', '.join(assumed)}): the wiring does not state them, so the "
                                           f"simulator assumed 0 V at a reading of 0 and {board['logic_v']} V at 1")
                    title = "The firmware passes every acceptance scenario on a simulated MCU"
                    if res is None:
                        checks.append({"id": "fw_behaviour", "title": title, "ok": False, "detail": f"simulator error: {slog[-400:]}"})
                    else:
                        fails = [f"{x['name']}: {'; '.join(x.get('problems') or ['failed'])}" for x in res["scenarios"] if not x["ok"]]
                        if res.get("hold_ok") is False:
                            fails.append("held press: must toggle exactly once (debounce, no flicker)")
                        pressed = res.get("hold_ok") is not None
                        if fails:
                            detail = ", ".join(fails) + (" - the simulated button bounces for 4 ms like a real one; debounce properly" if pressed else "")
                        else:
                            detail = f"{len(res['scenarios'])} scenarios" + (" and the held-press test pass (with 4 ms contact bounce injected)" if pressed else " pass")
                        checks.append({"id": "fw_behaviour", "title": title, "ok": not fails, "detail": detail})
                        if res.get("not_simulated"):
                            not_checked.append("scenarios not simulated (no pin reads what they set, or nothing to watch): "
                                               f"{', '.join(res['not_simulated'])}")
                        shots = [{"scenario": x["name"], "expect": x.get("show"), "file": x["screen"], "lit_pixels": x.get("lit_pixels")}
                                 for x in res["scenarios"] if x.get("screen")]
                        if any("display_hash" in x for x in res["scenarios"]):
                            not_checked.append("what the display shows: each scenario's screen is saved as a picture, but no code compares "
                                               "the picture with what the scenario expects" if shots else
                                               "what the display shows: the simulator checks only that the display is written to and that "
                                               "scenarios expecting different things send it different bytes")
                        note = "Compiled and simulated." if not fails else ""

    bad = settle("firmware_bench", checks)
    out_file.write_text(json.dumps({"checks": checks, "not_checked": not_checked, "screens": shots}, indent=1))
    if bad:
        return False, "; ".join(f"{c['title']}: {c['detail']}" for c in bad)[:900], files + [out_file]
    files = files + sorted((d / "firmware" / "screens").glob("*.png")) if (d / "firmware" / "screens").exists() else files
    unproven = f" Not proven: {'; '.join(not_checked)}." if not_checked else ""
    return True, (f"ok: {len(checks)} checks passed on the {board['name']}. {note}{unproven}"[:900] + advice(checks))[:1400], files + [out_file]
