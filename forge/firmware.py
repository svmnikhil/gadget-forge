"""Compile the sketch and run the behaviour scenarios on a simulated ATmega328P.

Two toolchains, used in preference order and both optional:
- arduino-cli (the real Arduino core; `brew install arduino-cli`, then
  `arduino-cli core install arduino:avr`)
- avr-gcc with the bundled minimal core shim (sim/shim/arduino_min.cpp)

Simulation needs node with avr8js installed in sim/ (`cd sim && npm install`).
When a tool is missing, callers get (None, hint) and record it as not checked
instead of failing: the design gate stays honest about what was not proven.
"""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIM = ROOT / "sim"
FQBN = "arduino:avr:nano"


def compile_hint():
    import os
    if os.environ.get("GF_FW_OFF"):
        return "firmware checks disabled (GF_FW_OFF)"
    if shutil.which("arduino-cli") or shutil.which("avr-gcc"):
        return None
    return "install arduino-cli (brew install arduino-cli; arduino-cli core install arduino:avr) or avr-gcc"


def sim_hint():
    if not shutil.which("node"):
        return "install node (brew install node) to simulate firmware"
    if not (SIM / "node_modules" / "avr8js").exists():
        return "run: cd sim && npm install   (fetches the avr8js simulator)"
    return None


def _run(cmd, cwd=None, timeout=240):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def compile_sketch(firmware: str, workdir: Path | None = None):
    """Returns (hex_path, log) on success, (None, log_or_hint) on failure or missing tools."""
    hint = compile_hint()
    if hint:
        return None, hint
    work = Path(workdir or tempfile.mkdtemp(prefix="gf-fw-"))
    work.mkdir(parents=True, exist_ok=True)
    if shutil.which("arduino-cli"):
        sk = work / "sketch"
        sk.mkdir(exist_ok=True)
        (sk / "sketch.ino").write_text(firmware)
        code, log = _run(["arduino-cli", "compile", "--fqbn", FQBN, "--output-dir", str(work / "build"), str(sk)])
        if code != 0:
            return None, log[-2000:]
        for name in ("sketch.ino.hex", "sketch.ino.with_bootloader.hex"):
            p = work / "build" / name
            if p.exists() and "with_bootloader" not in name:
                return p, log[-500:]
        hexes = sorted((work / "build").glob("*.hex"))
        plain = [h for h in hexes if "bootloader" not in h.name]
        return (plain[0] if plain else hexes[0]) if hexes else None, log[-500:]
    # avr-gcc + minimal shim
    src = work / "sketch.cpp"
    src.write_text('#include <stdint.h>\n'
                   'typedef unsigned char uint8_t_chk;\n'
                   '#define INPUT 0\n#define OUTPUT 1\n#define INPUT_PULLUP 2\n#define LOW 0\n#define HIGH 1\n'
                   'extern void pinMode(uint8_t, uint8_t); extern void digitalWrite(uint8_t, uint8_t);\n'
                   'extern int digitalRead(uint8_t); extern unsigned long millis(); extern void delay(unsigned long);\n'
                   'extern int analogRead(uint8_t);\n'
                   '#define A0 14\n#define A1 15\n#define A2 16\n#define A3 17\n#define A4 18\n#define A5 19\n'
                   + firmware)
    elf, hexf = work / "fw.elf", work / "fw.hex"
    code, log = _run(["avr-gcc", "-mmcu=atmega328p", "-DF_CPU=16000000UL", "-Os", "-I", str(SIM / "shim"), "-o", str(elf),
                      str(src), str(SIM / "shim" / "arduino_min.cpp")])
    if code != 0:
        return None, log[-2000:]
    code, log2 = _run(["avr-objcopy", "-O", "ihex", "-R", ".eeprom", str(elf), str(hexf)])
    if code != 0:
        return None, log2[-2000:]
    return hexf, "compiled with avr-gcc + minimal core shim"


def as_readings(behaviour):
    """A scenario's knob position or room light is a reading like any sensor's: the voltage on the pin that reads
    'knob' or 'light'. -> the scenarios with those moved into `sense`."""
    out = []
    for sc in behaviour:
        sc = dict(sc)
        for k in ("knob", "light"):
            if sc.get(k) is not None:
                sc["sense"] = {**(sc.get("sense") or {}), k: sc.pop(k)}
            else:
                sc.pop(k, None)
        out.append(sc)
    return out


def simulate(hex_path: Path, behaviour: list, btn_pin=None, led_pin=None, sense=None, display=False, screens=None, buttons=None, sound=None):
    """Run every scenario. `sense` maps a scenario's sense name to the ADC pin that reads it, either as the pin
    name or as {pin, v0, v1}: the volts on the pin at a reading of 0.0 and of 1.0. `display` says a display hangs
    on the I2C bus; `screens` is a folder to save each scenario's screen in as a picture.
    Returns (result_dict, log) or (None, hint/log)."""
    hint = sim_hint()
    if hint:
        return None, hint
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(behaviour, f)
        beh = f.name
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump({"btn": btn_pin, "led": led_pin, "sense": sense or {}, "display": bool(display), "buttons": buttons or {}, "sound": sound,
                   "screens": str(screens) if screens else None}, f)
        pins = f.name
    code, out = _run(["node", str(SIM / "run_avr.mjs"), str(hex_path), beh, pins], cwd=SIM)
    if code != 0:
        return None, out[-2000:]
    try:
        return json.loads(out.splitlines()[-1]), ""
    except Exception:
        return None, out[-2000:]
