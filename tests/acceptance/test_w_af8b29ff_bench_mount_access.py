"""W-af8b29ff: every bench part in catalogue/bench.json gains dims, mount, access and mountSource; the jumper
kit gains only "wiring": true. Nothing that was there before changes.

dims is {d, l, zone} in mm, from the entry's own mech.bbox: the part is a cylinder whose length l is one side of
the box and whose diameter d covers the other two (from the larger of them up to their diagonal).
"""
import json
import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
BENCH_FILE = REPO / "catalogue" / "bench.json"
DATASHEETS = REPO / "catalogue" / "datasheets"

MOUNT = {"pcb", "screw", "clip", "press_fit", "panel_nut", "cradle", "adhesive"}
ACCESS = {"none", "touch", "light_out", "light_in", "cable", "airflow", "service"}
NEW = {"dims", "mount", "access", "mountSource"}
WIRING = "wire-jumper-kit"
TOL = 0.05


# -- the file as it stood before this item: no existing field may change ----------------------------------

def pin(name, role, col, side="same"):
    return {"name": name, "role": role, "at": [[col, side]]}


def src(vendor, country, url):
    return {"vendor": vendor, "country": country, "url": url}


def dk(url):
    return src("Digi-Key Canada", "CA storefront (ships from US)", url)


def cr(url="https://canadarobotix.com/"):
    return src("Canada Robotix", "CA (Markham, ON)", url)


def sheet(url, name, note, **constraints):
    return {"url": url, "file": "catalogue/datasheets/" + name, "key_constraints": {**constraints, "design_note": note}}


def base(pid, name, category, cost, **more):
    return {"partId": pid, "name": name, "category": category, "v1Allowed": True, "unitCost1": cost,
            "vendor": "generic", **more}


def part(pid, name, category, cost, pins, sim, shape, colour, bbox, source, sources, datasheet, verified=False, **more):
    return base(pid, name, category, cost, pins=pins, sim=sim, shape3d={"type": shape, "colour": colour},
                mech={"bbox": bbox}, verified=verified, source=source, sources=sources, datasheet=datasheet, **more)


def face(kind, d, treatment="hole", **more):
    return {"kind": kind, "treatment": treatment, "d": d, **more}


U = "https://www.universal-solder.ca/"
DKH = "https://www.digikey.ca/"
DKF = DKH + "en/products/filter/"
PCB = "https://www.pcboard.ca/high-power-led-and-accessories/high-power-led/high-power-led-3-watt.html"
US = src("Universal Solder (CANADUINO)", "CA (Windsor, ON)", U)
X2 = src("X2 Robotics", "CA", "https://x2robotics.ca/")
UX = [US, X2]
E = "either end"
TYP = "typical part; check the datasheet of the one you buy"
THT = "typical through-hole part; check the datasheet of the one you buy"
CONTACT = ("solderless contacts: keep sustained branches under ~500 mA and expect 30-50 milliohm per worn contact",
           "~1 A per contact, degrades with wear")
RB = [pin("+", "red lead", 0), pin("-", "black lead", 2)]


def bb(pid, name, cost, x, y, columns, rails):
    return base(pid, name, "breadboard", cost, mech={"bbox": [x, y, 8.5]},
                strips={"columns": columns, "pitch": 2.54, "rows_top": "abcde", "rows_bottom": "fghij",
                        "centre_gap_mm": 7.62, "power_rails": rails},
                verified=False, source="typical dimensions; makers differ by about 1 mm, measure yours",
                sources=[US], datasheet=sheet(U, pid + ".html", CONTACT[0], contact_rating_a=CONTACT[1]))


def led5(pid, name, cost, vf, lumens, colour, vf_v, note):
    return part(pid, name, "led", cost, [pin("A", "anode (long leg)", 0), pin("K", "cathode (short leg, flat side)", 1)],
                {"type": "led", "vf": vf, "max_mA": 20, "lumens_typ": lumens, "at_mA": 20}, "led5", colour,
                [5, 5, 8.6], THT, UX, sheet(U, pid + ".html", note, vf_v=vf_v, if_ma_max=20),
                interface=face("light", 9, "window"))


def holder(pid, name, cost, v, r_int, mah, max_ma, bbox, datasheet, note):
    return part(pid, name, "power", cost, RB,
                {"type": "battery", "v": v, "r_int": r_int, "capacity_mah": mah, "max_mA": max_ma}, "box", "#2b2f33",
                bbox, TYP, [US, cr()], datasheet, note=note)


BEFORE = [
 bb("bb-830", "Solderless breadboard, 830 tie points", 6.0, 165.1, 54.6, 63, 4),
 bb("bb-400", "Solderless breadboard, 400 tie points (half size)", 4.0, 82.0, 54.6, 30, 4),
 bb("bb-170", "Mini breadboard, 170 tie points", 2.5, 45.7, 34.3, 17, 0),
 led5("led-5mm-red", "LED 5 mm red", 0.2, 2.0, 0.8, "#d8342a", "1.8-2.2", "indicator class (~1 lm)"),
 led5("led-5mm-white", "LED 5 mm white", 0.3, 3.0, 3.0, "#f4f1e6", "2.8-3.4",
  "indicator class (~3 lm); not an illumination part"),
 part("res-tht", "Resistor 1/4 W through-hole", "resistor", 0.05, [pin("1", E, 0), pin("2", E, 3)],
  {"type": "resistor"}, "axial", "#c9a66b", [2.4, 6.3, 2.4], THT, UX,
  sheet(U, "res-tht.html", "signal-level only; 0.2 W derated ceiling", rating_w=0.25),
  needsValue=True, note="state its value, e.g. '220' or '10k'"),
 part("btn-tact-6mm", "Tactile pushbutton 6 mm", "switch", 0.15,
  [pin("1", "one side (both legs on this side are joined)", 0, "both"),
   pin("2", "other side; joined to 1 while pressed", 2, "both")],
  {"type": "switch"}, "button", "#2b2b2b", [6, 6, 5], THT, UX,
  sheet(U, "btn-tact-6mm.html", "signal-level only; never switch the lamp branch through it",
   type="6 mm tactile momentary", rating="12 V 50 mA typical"),
  note="straddles the centre gap, so each pin joins the top and bottom strip of its column",
  interface=face("press", 14, must_expose=True)),
 part("pot-10k-trim", "Potentiometer 10k, breadboard trimmer", "pot", 0.9,
  [pin("1", "end at knob 0.0", 0), pin("W", "wiper", 1), pin("3", "end at knob 1.0", 2)],
  {"type": "pot", "ohms": 10000}, "pot", "#2f5fa8", [9.5, 9.5, 5], THT, UX,
  sheet(U, "pot-10k-trim.html", "wiper current must stay in the mA range", ohms=10000, rating_w=0.1),
  interface=face("knob", 12, must_expose=True)),
 part("ldr-gl5528", "Photoresistor GL5528", "sensor", 0.4, [pin("1", E, 0), pin("2", E, 2)],
  {"type": "ldr", "dark": 1000000, "bright": 5000}, "ldr", "#b8562e", [5.1, 4.3, 2.4], THT, UX,
  sheet(U, "ldr-gl5528.html", "wide part-to-part spread; thresholds need per-unit calibration",
   r_bright_ohm="~5-10k", r_dark_ohm=">=1M"),
  interface=face("sense_light", 7)),
 part("buzzer-active-5v", "Active buzzer 5 V", "buzzer", 0.8, [pin("+", "positive (marked)", 0), pin("-", "negative", 3)],
  {"type": "load", "ohms": 170}, "buzzer", "#1c1c1c", [12, 12, 9.5], THT, UX,
  sheet(U, "buzzer-active-5v.html", "active type: drive with DC, it tones itself", v=5, i_ma="~30"),
  interface=face("sound", 10)),
 base(WIRING, "Jumper wire kit, male to male", "wire", 3.5, verified=False, source="any kit", sources=[US],
  datasheet=sheet(U, "wire-jumper-kit.html", CONTACT[0], contact_rating_a=CONTACT[1])),
 part("led-module-3w-white", "LED module 3 W warm white (star PCB, wire leads)", "led", 2.5,
  [pin("A", "anode lead (marked +)", 0), pin("K", "cathode lead (marked -)", 4)],
  {"type": "led", "vf": 3.5, "max_mA": 700, "lumens_typ": 240, "at_mA": 675, "rd": 1.0}, "buzzer", "#fdf3cf",
  [20, 20, 14], "PCBoard.ca spec page for WWL-3W-120-02; confirm against the shipped part", [src("PCBoard.ca", "CA", PCB)],
  sheet(PCB, "led-module-3w-white.html",
   "Vf is a full volt above a 5 mm LED: size the ballast from (5 - 3.5) V, and keep worst-case current (Vf 3.4) "
   "under 700 mA. The star alone cannot shed 3 W continuously - keep it in free air or add a heatsink",
   model="WWL-3W-120-02 (warm white 3 W star)", vf_v="3.4-3.6 (typ 3.5)", if_ma_typ="650-700", lumens=240,
   cct_k=3500, viewing_deg=120),
  verified=True,
  note="1-3 W star emitter with wire leads into the breadboard; the star sits flat beside them. Dissipates real "
       "heat: it must stay exposed (window) and never run fully covered.",
  interface=face("light", 24, "window", must_expose=True)),
 part("mosfet-irlz44n", "Logic-level N-MOSFET IRLZ44N (TO-220)", "transistor", 0.6,
  [pin("G", "gate (pin 1, left facing the label)", 0), pin("D", "drain (pin 2, middle; also the tab)", 1),
   pin("S", "source (pin 3, right)", 2)],
  {"type": "nmos", "vth": 2.0}, "to220", "#2f2f2f", [10, 4.6, 20],
  "Infineon datasheet Rev 2.1 (2026-08-12) via Digi-Key Canada listing",
  [dk(DKH + "en/products/detail/infineon-technologies/IRLZ44NPBF/811808")],
  sheet("https://www.infineon.com/assets/row/public/documents/24/49/infineon-irlz44npbf-datasheet-en.pdf",
   "mosfet-irlz44n.pdf",
   "logic-level: fully enhanced at 5 V gate drive; gate floats below threshold at boot, so a gate pull-down to "
   "source is required when switching a live supply",
   vgs_th_v="1.0 min / 2.0 max (at 250 uA)", rds_on_ohm="0.022 max at Vgs 10 V (slightly higher at 5 V)",
   id_a_25c=47, vgs_abs_max_v=16, vdss_v=55, package="TO-220AB"),
  verified=True,
  note="switches heavy loads (LED modules, strips) on its drain; gate drives directly from a 5 V pin through a "
       "small resistor. Fully on at 5 V gate drive."),
 part("res-power-5w", "Resistor 5 W wirewound (power)", "resistor", 0.5, [pin("1", E, 0), pin("2", E, 6)],
  {"type": "resistor", "max_w": 5}, "axial", "#e8e4da", [9.5, 24, 9.5], TYP,
  [dk(DKF + "through-hole-resistors/53?s=N4IgTCBcDaIE4FMDOBLABAYwPYDsAuAhgDYgC6AvkA"), US],
  sheet(DKF + "through-hole-resistors/53", "res-power-5w.html",
   "derate to 80% (4 W) in still air; body runs hot at rated power - keep clear of plastic",
   rating_w=5, type="wirewound, axial", tolerance="5% typical"),
  needsValue=True,
  note="for current-limiting at hundreds of mA, where a 1/4 W resistor would burn; state its value, e.g. '2.2' or '3.3'"),
 part("psu-5v-2a", "5 V / 2 A power feed (USB breakout, bare leads)", "power", 2.0,
  [pin("+", "5 V lead (red)", 0), pin("-", "ground lead (black)", 2)],
  {"type": "psu5", "v": 5.0, "max_mA": 2000}, "box", "#394b59", [15, 10, 12], TYP,
  [US, cr("https://canadarobotix.com/collections/arduino-and-accessories")],
  sheet(U, "psu-5v-2a.html",
   "output quality depends on the wall adapter; share ground with the dev board or gate drive is unreferenced",
   v_out="5.0 V nominal (USB adapter)", i_max_a=2.0),
  note="a USB breakout board fed by a 5 V 2 A wall adapter; powers heavy loads directly so the dev board's own USB "
       "rail stays within its limit. Its ground lead must share the board's GND net.",
  interface=face("usb", 10)),
 holder("bh-4aa", "Battery holder 4xAA (6 V, JST/bare leads)", 1.5, 6.0, 0.6, 2400, 1500, [63, 58, 17],
  sheet(U, "bh-4aa.html",
   "feeds VIN (regulator input) - never the 5 V pin directly; a shorted downstream fault draws amps, so the + lead "
   "needs a series fuse",
   v_nominal="6.0 V fresh alkaline (6.4 down to ~4.4 over discharge)", capacity_mah="~2000-2700 alkaline AA",
   r_int_ohm="~0.15 per cell, rising with age", short_circuit_a="several amps"),
  "primary power path for portable gadgets; 6 V into VIN. The + lead must run through a PTC fuse."),
 holder("bh-6aa", "Battery holder 6xAA (9 V, bare leads)", 2.0, 9.0, 0.9, 2400, 1500, [63, 86, 17],
  sheet(U, "bh-6aa.html", "comfortable VIN voltage for the Nano's regulator; same fuse rule as every battery pack",
   v_nominal="9.0 V fresh (9.6 down to ~6.6)", capacity_mah="~2000-2700 alkaline AA"),
  "9 V into VIN with regulator headroom; + lead through a PTC fuse."),
 holder("bh-4aaa", "Battery holder 4xAAA (6 V, bare leads)", 1.5, 6.0, 1.0, 1000, 800, [53, 48, 14],
  sheet(U, "bh-4aaa.html", "smaller and lighter than AA at under half the runtime; same VIN and fuse rules",
   v_nominal="6.0 V fresh", capacity_mah="~850-1200 alkaline AAA"),
  "compact 6 V pack; + lead through a PTC fuse."),
 part("battery-liion-5v", "Sealed Li-ion pack with 5 V USB output (power-bank cell)", "power", 12.0,
  [pin("+", "5 V lead (USB breakout red)", 0), pin("-", "ground lead (black)", 2)],
  {"type": "battery", "v": 5.0, "r_int": 0.1, "capacity_mah": 5000, "max_mA": 2000}, "box", "#394b59",
  [95, 45, 25], TYP, [cr(), US],
  sheet("https://canadarobotix.com/", "battery-liion-5v.html",
   "rechargeable, protected pack: its BMS limits current, but the bench rule still puts a fuse in the + lead; "
   "feeds the 5 V pin or a heavy branch directly",
   v_out="5.0 V regulated by the pack's own boost converter",
   capacity_mah="2500-10000 at 3.7 V internal (derate ~30% at 5 V)"),
  note="the rechargeable sealed-pack option; 5 V regulated out, charges over its own USB."),
 part("ptc-fuse", "PTC resettable fuse (radial)", "protection", 0.4, [pin("1", E, 0), pin("2", E, 2)],
  {"type": "resistor", "fixed_ohms": 0.15, "max_w": 1}, "axial", "#f2c744", [8, 4, 11], TYP, [dk(DKH), US],
  sheet(DKF + "ptc-resettable-fuses/150", "ptc-fuse.html",
   "goes in series with every battery or supply + lead; pick hold >= 1.3x the branch's worst-case draw and well "
   "under the source's short-circuit current",
   hold_a="state as the value, e.g. '0.5' or '1.1' (hold current)", trip="~2x hold", r_ohm="~0.1-0.3 when cold"),
  needsValue=True, note="resettable overcurrent protection; state its hold current in amps as the value, e.g. '0.5'"),
 part("diode-1n5817", "Schottky diode 1N5817 (reverse-polarity guard)", "protection", 0.3,
  [pin("A", "anode (toward the battery +)", 0), pin("K", "cathode (banded end, toward the load)", 2)],
  {"type": "diode", "vf": 0.35, "max_mA": 1000}, "axial", "#1d1d1d", [5.3, 4, 8], TYP, [dk(DKH), US],
  sheet(DKF + "diodes-rectifiers-single/280", "diode-1n5817.pdf",
   "in series after the fuse on a battery + lead: a reversed pack then just doesn't conduct; costs ~0.35 V of headroom",
   vf_v="0.32-0.45 at 0.1-1 A", if_a=1.0, vr_v=20),
  note="series reverse-polarity protection for battery packs; band toward the load"),
]

# Plain from each part's own interface: partId -> the access it must list.
OBVIOUS = {"led-5mm-red": "light_out", "led-5mm-white": "light_out", "led-module-3w-white": "light_out",
           "btn-tact-6mm": "touch", "pot-10k-trim": "touch", "ldr-gl5528": "light_in", "psu-5v-2a": "cable",
           "bh-4aa": "service", "bh-6aa": "service", "bh-4aaa": "service"}
# Parts nobody reaches, sees or services.
NEEDS_NOTHING = ["res-tht", "ptc-fuse", "diode-1n5817"]


def _entries():
    entries = json.loads(BENCH_FILE.read_text())
    assert isinstance(entries, list) and entries, "catalogue/bench.json is not a non-empty list"
    return entries


def _placed():
    return [e for e in _entries() if e.get("partId") != WIRING]


def _words(entry, field, vocabulary):
    pid, value = entry.get("partId"), entry.get(field)
    assert isinstance(value, list) and value, f"{pid}: {field} is not a non-empty list"
    for word in value:
        assert isinstance(word, str) and word in vocabulary, f"{pid}: {field} uses {word!r}"
    assert len(set(value)) == len(value), f"{pid}: {field} repeats a word"
    return value


def test_the_same_entries_are_there_in_the_same_order():
    assert [e.get("partId") for e in _entries()] == [e["partId"] for e in BEFORE]


def test_every_placed_part_passes_the_shell_layouts_own_input_check():
    from forge import shell_layout
    placed = [e for e in _entries() if e.get("wiring") is not True]
    assert len(placed) == len(BEFORE) - 1, "exactly one entry, the jumper kit, is wiring"
    assert len(shell_layout._checked(placed)) == len(placed)


def test_the_jumper_kit_is_marked_as_wiring_and_is_not_a_placed_part():
    kit = {e["partId"]: e for e in _entries()}[WIRING]
    assert kit.get("wiring") is True
    for entry in _placed():
        assert "wiring" not in entry, f"{entry['partId']} is marked as wiring"


def test_dims_come_from_the_parts_own_bbox():
    for entry in _placed():
        pid, dims, bbox = entry["partId"], entry.get("dims"), entry["mech"]["bbox"]
        assert isinstance(dims, dict) and set(dims) == {"d", "l", "zone"}, f"{pid}: dims is not {{d, l, zone}}"
        d, l = dims["d"], dims["l"]
        for v in (d, l):
            assert isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0, f"{pid}: dims holds {v!r}"
        assert isinstance(dims["zone"], str) and dims["zone"].strip(), f"{pid}: dims has no zone"
        fits = False
        for i in range(3):
            a, b = [bbox[k] for k in range(3) if k != i]
            fits = fits or (abs(l - bbox[i]) <= TOL and max(a, b) - TOL <= d <= math.hypot(a, b) + TOL)
        assert fits, f"{pid}: dims d={d} l={l} is not a cylinder around its bbox {bbox}"


def test_mount_and_access_use_only_the_shared_words():
    for entry in _placed():
        pid = entry["partId"]
        mount, access = _words(entry, "mount", MOUNT), _words(entry, "access", ACCESS)
        if "none" in access:
            assert access == ["none"], f"{pid}: access mixes none with {access}"
        assert set(mount) != MOUNT, f"{pid}: mount lists every way there is"
        assert set(access) != ACCESS - {"none"}, f"{pid}: access lists every kind there is"


def test_datasheet_is_claimed_only_where_a_datasheet_is_there_to_read():
    for entry in _placed():
        pid = entry["partId"]
        assert entry.get("mountSource") in ("judged", "datasheet"), f"{pid}: mountSource is {entry.get('mountSource')!r}"
        if entry["mountSource"] == "datasheet":
            sheets = [f for f in DATASHEETS.glob(pid + ".*") if f.is_file()] if DATASHEETS.is_dir() else []
            assert sheets, f"{pid}: mountSource is datasheet but catalogue/datasheets/ holds no file for it"


def test_the_obvious_cases():
    now = {e["partId"]: e for e in _entries()}
    for pid, needed in OBVIOUS.items():
        access = _words(now[pid], "access", ACCESS)
        assert needed in access, f"{pid} must need {needed}; it lists {access}"
    for pid in NEEDS_NOTHING:
        assert _words(now[pid], "access", ACCESS) == ["none"], f"{pid} needs no access"


def test_no_existing_field_changed_and_no_other_field_was_added():
    now = {e["partId"]: e for e in _entries()}
    for old in BEFORE:
        pid = old["partId"]
        assert pid in now, f"{pid} is gone"
        new = now[pid]
        added = {"wiring"} if pid == WIRING else NEW
        assert set(new) == set(old) | added, f"{pid}: fields are {sorted(new)}"
        for key, value in old.items():
            assert new[key] == value, f"{pid}: {key} changed"
