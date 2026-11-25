"""W-cb1d3e8b: every part in catalogue/parts.json gains mount, access and mountSource; nothing else changes."""
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PARTS_FILE = REPO / "catalogue" / "parts.json"
DATASHEETS = REPO / "catalogue" / "datasheets"

MOUNT = {"pcb", "screw", "clip", "press_fit", "panel_nut", "cradle", "adhesive"}
ACCESS = {"none", "touch", "light_out", "light_in", "cable", "airflow", "service"}
SOURCES = {"judged", "datasheet"}
NEW = {"mount", "access", "mountSource"}

# The file as it stood before this item: no existing field may change.
BEFORE = json.loads(r'''[
 {"partId": "led-xpl-hi", "name": "Cree XP-L HI 3V LED on 20mm MCPCB", "category": "led", "vendor": "Digi-Key", "unitCost1": 6.9, "unitCost10": 5.8, "v1Allowed": true, "kicadSymbol": "Device:LED", "kicadFootprint": "LED_SMD:LED_Cree-XP", "dims": {"d": 20.0, "l": 4.0, "zone": "head"}, "sim": {"type": "led", "vf": 3.0}, "pins": "1=cathode(K), 2=anode(A)"},
 {"partId": "drv-cc-1a5", "name": "Constant-current buck LED driver module 1.5A", "category": "driver", "vendor": "Adafruit", "unitCost1": 4.5, "unitCost10": 3.9, "v1Allowed": true, "kicadSymbol": "Connector:Conn_01x04_Pin", "kicadFootprint": "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical", "dims": {"d": 17.0, "l": 8.0, "zone": "body"}, "sim": {"type": "led_driver"}, "pins": "1=VIN+, 2=GND, 3=LED+ (to LED anode), 4=LED- (to LED cathode)"},
 {"partId": "sw-latch-8mm", "name": "Latching pushbutton 8mm SPST", "category": "switch", "vendor": "Digi-Key", "unitCost1": 1.2, "unitCost10": 0.95, "v1Allowed": true, "kicadSymbol": "Switch:SW_SPST", "kicadFootprint": "Button_Switch_THT:SW_PUSH_6mm", "dims": {"d": 8.0, "l": 12.0, "zone": "body"}, "sim": {"type": "switch"}, "pins": "1, 2 (closed when on)"},
 {"partId": "bat-18650-holder", "name": "18650 holder, PCB mount", "category": "battery", "vendor": "Digi-Key", "unitCost1": 1.6, "unitCost10": 1.3, "v1Allowed": true, "kicadSymbol": "Device:Battery_Cell", "kicadFootprint": "Battery:BatteryHolder_Keystone_1042_1x18650", "dims": {"d": 18.6, "l": 65.2, "zone": "body"}, "sim": {"type": "vsource", "v": 3.7}, "pins": "1=positive, 2=negative"},
 {"partId": "fuse-poly-2a", "name": "Polyfuse 2A resettable", "category": "protection", "vendor": "Digi-Key", "unitCost1": 0.6, "unitCost10": 0.45, "v1Allowed": true, "kicadSymbol": "Device:Polyfuse", "kicadFootprint": "Fuse:Fuse_1812_4532Metric", "dims": {"d": 5.0, "l": 2.0, "zone": "body"}, "sim": {"type": "fuse"}, "pins": "1, 2"},
 {"partId": "mcu-attiny85", "name": "ATtiny85 microcontroller", "category": "mcu", "vendor": "Digi-Key", "unitCost1": 1.8, "unitCost10": 1.5, "v1Allowed": false, "kicadSymbol": "MCU_Microchip_ATtiny:ATtiny85-20P", "kicadFootprint": "Package_DIP:DIP-8_W7.62mm"},
 {"partId": "mod-esp32-devkit", "name": "ESP32 DevKit module", "category": "module", "vendor": "Adafruit", "unitCost1": 9.9, "unitCost10": 8.9, "v1Allowed": false, "kicadSymbol": "RF_Module:ESP32-WROOM-32", "kicadFootprint": "RF_Module:ESP32-WROOM-32"},
 {"partId": "fan-pwm-mosfet", "name": "N-MOSFET logic-level TO-220 (turns on above 2 V gate-source)", "category": "transistor", "vendor": "Digi-Key", "unitCost1": 1.1, "unitCost10": 0.85, "v1Allowed": true, "kicadSymbol": "Device:Q_NMOS_GDS", "kicadFootprint": "Package_TO_SOT_THT:TO-220-3_Vertical", "sim": {"type": "nmos", "vth": 2.0}, "pins": "1=gate, 2=drain, 3=source"},
 {"partId": "pot-10k", "name": "10k potentiometer", "category": "passive", "vendor": "Digi-Key", "unitCost1": 0.9, "unitCost10": 0.7, "v1Allowed": true, "kicadSymbol": "Device:R_Potentiometer", "kicadFootprint": "Potentiometer_THT:Potentiometer_Bourns_3386P_Vertical", "sim": {"type": "pot"}, "pins": "1=end at knob 0.0, 2=wiper, 3=end at knob 1.0; resistance from pin 1 to the wiper = knob x R, so wire pin 1 to the low side (GND) and pin 3 to the high side if turning the knob up must raise the wiper voltage"},
 {"partId": "res-0603", "name": "Resistor 0603 (any value)", "category": "passive", "vendor": "Digi-Key", "unitCost1": 0.1, "unitCost10": 0.02, "v1Allowed": true, "kicadSymbol": "Device:R", "kicadFootprint": "Resistor_SMD:R_0603_1608Metric", "sim": {"type": "resistor"}, "pins": "1, 2 (put the resistance in the value, e.g. 10k)"},
 {"partId": "psu-usb-5v", "name": "USB 5V wall adapter with 2-pin breakout (plugs into the wall)", "category": "power", "vendor": "Adafruit", "unitCost1": 6.5, "unitCost10": 5.5, "v1Allowed": true, "kicadSymbol": "Connector:Conn_01x02_Pin", "kicadFootprint": "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical", "dims": {"d": 22.0, "l": 14.0, "zone": "body"}, "sim": {"type": "vsource", "v": 5.0}, "pins": "1=+5V, 2=GND"},
 {"partId": "led-5mm-warm", "name": "Warm white 5mm LED", "category": "led", "vendor": "Digi-Key", "unitCost1": 0.4, "unitCost10": 0.25, "v1Allowed": true, "kicadSymbol": "Device:LED", "kicadFootprint": "LED_THT:LED_D5.0mm", "dims": {"d": 5.0, "l": 9.0, "zone": "body"}, "sim": {"type": "led", "vf": 3.0}, "pins": "1=cathode(K), 2=anode(A)"},
 {"partId": "ldr-gl5528", "name": "Photoresistor (LDR) GL5528", "category": "sensor", "vendor": "Adafruit", "unitCost1": 0.95, "unitCost10": 0.7, "v1Allowed": true, "kicadSymbol": "Device:R_Photo", "kicadFootprint": "OptoDevice:R_LDR_5.1x4.3mm_P3.4mm_Vertical", "dims": {"d": 5.1, "l": 3.0, "zone": "body"}, "sim": {"type": "ldr", "bright": 5000, "dark": 500000}, "pins": "1, 2 (about 5k in light, 500k in the dark)"},
 {"partId": "npn-2n3904", "name": "NPN transistor 2N3904", "category": "transistor", "vendor": "Digi-Key", "unitCost1": 0.35, "unitCost10": 0.2, "v1Allowed": true, "kicadSymbol": "Transistor_BJT:2N3904", "kicadFootprint": "Package_TO_SOT_THT:TO-92_Inline", "dims": {"d": 5.0, "l": 5.0, "zone": "body"}, "sim": {"type": "npn", "beta": 150}, "pins": "1=emitter, 2=base, 3=collector"},
 {"partId": "res-tht", "name": "Resistor, through-hole (any value)", "category": "passive", "vendor": "Digi-Key", "unitCost1": 0.1, "unitCost10": 0.03, "v1Allowed": true, "kicadSymbol": "Device:R", "kicadFootprint": "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal", "dims": {"d": 2.5, "l": 7.0, "zone": "body"}, "sim": {"type": "resistor"}, "pins": "1, 2 (put the resistance in the value, e.g. 10k)"}
]''')

# Obvious cases: partId -> (access kinds it must list, access kinds that would plainly be wrong).
OBVIOUS = {
    "sw-latch-8mm": ({"touch"}, {"none", "light_in", "airflow"}),
    "pot-10k": ({"touch"}, {"none", "light_out", "light_in", "airflow"}),
    "led-xpl-hi": ({"light_out"}, {"none", "touch", "light_in", "cable", "service"}),
    "led-5mm-warm": ({"light_out"}, {"none", "touch", "light_in", "cable", "service", "airflow"}),
    "ldr-gl5528": ({"light_in"}, {"none", "touch", "light_out", "cable", "service", "airflow"}),
    "bat-18650-holder": ({"service"}, {"none", "light_out", "light_in"}),
    "psu-usb-5v": ({"cable"}, {"none", "touch", "light_out", "light_in"}),
}
# Parts nobody reaches, sees or services: they need no access at all.
NEEDS_NOTHING = ["res-0603", "res-tht", "fuse-poly-2a", "npn-2n3904"]
# Surface-mount parts can only be held by their board.
PCB_ONLY = ["res-0603", "fuse-poly-2a"]


def _parts():
    parts = json.loads(PARTS_FILE.read_text())
    assert isinstance(parts, list) and parts, "catalogue/parts.json is not a non-empty list"
    return parts


def _by_id():
    return {p["partId"]: p for p in _parts()}


def _words(part, field, vocabulary):
    pid = part.get("partId")
    assert field in part, f"{pid} has no {field}"
    value = part[field]
    assert isinstance(value, list), f"{pid}: {field} is not a list"
    assert value, f"{pid}: {field} is empty"
    for word in value:
        assert isinstance(word, str), f"{pid}: {field} holds {word!r}, not a word"
        assert word in vocabulary, f"{pid}: {field} uses {word!r}, outside {sorted(vocabulary)}"
    assert len(set(value)) == len(value), f"{pid}: {field} repeats a word"
    return value


def test_the_same_parts_are_there_in_the_same_order():
    assert [p.get("partId") for p in _parts()] == [p["partId"] for p in BEFORE]


def test_every_part_has_a_mount_list_from_the_vocabulary():
    for part in _parts():
        _words(part, "mount", MOUNT)


def test_every_part_has_an_access_list_from_the_vocabulary():
    for part in _parts():
        _words(part, "access", ACCESS)


def test_none_is_never_mixed_with_another_access_kind():
    for part in _parts():
        access = _words(part, "access", ACCESS)
        if "none" in access:
            assert access == ["none"], f"{part['partId']}: access mixes none with {access}"


def test_every_part_says_where_the_values_came_from():
    for part in _parts():
        pid = part["partId"]
        assert "mountSource" in part, f"{pid} has no mountSource"
        assert part["mountSource"] in SOURCES, f"{pid}: mountSource is {part['mountSource']!r}"


def test_datasheet_is_claimed_only_where_a_datasheet_is_there_to_read():
    for part in _parts():
        pid = part["partId"]
        if part.get("mountSource") == "datasheet":
            sheets = [f for f in DATASHEETS.glob(pid + ".*") if f.is_file()] if DATASHEETS.is_dir() else []
            assert sheets, f"{pid}: mountSource is datasheet but catalogue/datasheets/ holds no datasheet for it"


@pytest.mark.parametrize("pid", sorted(OBVIOUS))
def test_the_obvious_cases(pid):
    needed, wrong = OBVIOUS[pid]
    access = set(_words(_by_id()[pid], "access", ACCESS))
    assert needed <= access, f"{pid} must need {sorted(needed)}; it lists {sorted(access)}"
    assert not (access & wrong), f"{pid} cannot need {sorted(access & wrong)}"


@pytest.mark.parametrize("pid", NEEDS_NOTHING)
def test_parts_nobody_reaches_need_no_access(pid):
    assert _words(_by_id()[pid], "access", ACCESS) == ["none"]


@pytest.mark.parametrize("pid", PCB_ONLY)
def test_surface_mount_parts_are_held_only_by_their_board(pid):
    assert _words(_by_id()[pid], "mount", MOUNT) == ["pcb"]


def test_the_pcb_mount_battery_holder_may_be_held_by_its_board():
    assert "pcb" in _words(_by_id()["bat-18650-holder"], "mount", MOUNT)


def test_the_lists_are_judged_part_by_part_not_filled_with_every_word():
    for part in _parts():
        pid = part["partId"]
        assert set(_words(part, "mount", MOUNT)) != MOUNT, f"{pid}: mount lists every way there is"
        assert set(_words(part, "access", ACCESS)) != ACCESS - {"none"}, f"{pid}: access lists every kind there is"


def test_no_existing_field_changed_and_only_the_three_fields_were_added():
    now = _by_id()
    for old in BEFORE:
        pid = old["partId"]
        assert pid in now, f"{pid} is gone"
        new = now[pid]
        assert set(new) == set(old) | NEW, f"{pid}: fields are {sorted(new)}"
        for key, value in old.items():
            assert new[key] == value, f"{pid}: {key} changed"
            assert type(new[key]) is type(value), f"{pid}: {key} changed type"
