"""W-6a4f8ed8: catalogue/boards/board-nano.json gains dims, access and mountSource. Nothing that was there before
changes: "mount" stays the string "breadboard" (forge/tray.py reads it) and no other field is added.

dims is {d, l, zone} in mm, from the entry's own mech.bbox: the board is a cylinder whose length l is one side of
the box and whose diameter d covers the other two (from the larger of them up to their diagonal).
"""
import json
import math
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BOARD_FILE = REPO / "catalogue" / "boards" / "board-nano.json"
DATASHEETS = REPO / "catalogue" / "datasheets"

ACCESS = {"none", "touch", "light_out", "light_in", "cable", "airflow", "service"}
NEW = {"dims", "access", "mountSource"}
TOL = 0.05


# -- the file as it stood before this item: no existing field may change ----------------------------------

def _pin(row, index, name, **more):
    return {"name": name, "row": row, "index": index, "x_mm": -7.62 if row == "A" else 7.62,
            "y_mm": round(3.81 + 2.54 * index, 2), **more}


def _io(row, index, name, gpio, *extra, **more):
    return _pin(row, index, name, caps=["din", "dout", *extra], max_mA=20, gpio=gpio, **more)


def _adc_only(index, name, gpio):
    return _pin("A", index, name, caps=["adc"], max_mA=0, gpio=gpio)


def _power(row, index, name, what):
    return _pin(row, index, name, power=what)


def _hole(x, y):
    return {"x": x, "y": y, "d": 1.78}


SERIAL = "USB serial; avoid for general I/O"

BEFORE = {
    "partId": "board-nano",
    "name": "Arduino Nano (ATmega328P)",
    "category": "dev_board",
    "v1Allowed": True,
    "unitCost1": 24.9,
    "vendor": "Arduino",
    "fqbn": "arduino:avr:nano",
    "logic_v": 5.0,
    "limits": {"gpio_mA": 20, "gpio_abs_max_mA": 40, "total_gpio_mA": 200, "rail_5V_mA_usb": 400,
               "rail_3V3_mA": 50, "vin_v": [6, 12], "pin5v_v": [4.75, 5.25]},
    "mount": "breadboard",
    "mech": {
        "bbox": [17.78, 43.18, 7.5],
        "pcb_t": 1.6,
        "header": {"rows": 2, "pins_per_row": 15, "pitch": 2.54, "row_spacing": 15.24, "pins_down": True},
        "holes": [_hole(-7.62, 1.27), _hole(7.62, 1.27), _hole(-7.62, 41.91), _hole(7.62, 41.91)],
        "ports": [{"name": "usb", "kind": "mini-B", "face": "-y", "pos": [0, 0, 3.6], "size": [7.7, 9.2, 3.9],
                   "mate_clearance_mm": 30}],
    },
    "pins": [
        _io("A", 0, "D13", 13, "spi", note="on-board LED and resistor load this pin"),
        _power("A", 1, "3V3", "3V3 out"),
        _power("A", 2, "AREF", "ADC reference"),
        _io("A", 3, "A0", 14, "adc"),
        _io("A", 4, "A1", 15, "adc"),
        _io("A", 5, "A2", 16, "adc"),
        _io("A", 6, "A3", 17, "adc"),
        {**_io("A", 7, "A4", 18, "adc", "i2c"), "bus": "sda"},      # bus added 2026-11-28 for module wiring checks
        {**_io("A", 8, "A5", 19, "adc", "i2c"), "bus": "scl"},
        _adc_only(9, "A6", 20),
        _adc_only(10, "A7", 21),
        _power("A", 11, "5V", "5V rail"),
        _power("A", 12, "RST", "reset (active low)"),
        _power("A", 13, "GND", "ground"),
        _power("A", 14, "VIN", "7-12 V in"),
        _io("B", 0, "D12", 12, "spi"),
        _io("B", 1, "D11", 11, "pwm", "spi"),
        _io("B", 2, "D10", 10, "pwm", "spi"),
        _io("B", 3, "D9", 9, "pwm"),
        _io("B", 4, "D8", 8),
        _io("B", 5, "D7", 7),
        _io("B", 6, "D6", 6, "pwm"),
        _io("B", 7, "D5", 5, "pwm"),
        _io("B", 8, "D4", 4),
        _io("B", 9, "D3", 3, "pwm"),
        _io("B", 10, "D2", 2),
        _power("B", 11, "GND", "ground"),
        _power("B", 12, "RST", "reset (active low)"),
        _io("B", 13, "RX0", 0, "uart", reserved=SERIAL),
        _io("B", 14, "TX1", 1, "uart", reserved=SERIAL),
    ],
    "verified": False,
    "source": "Arduino Nano pinout and ATmega328P datasheet limits, entered from memory; check every value against "
              "the official pinout PDF and board drawing before relying on it",
    "sources": [
        {"vendor": "Canada Robotix", "country": "CA (Markham, ON)",
         "url": "https://canadarobotix.com/collections/arduino-and-accessories"},
        {"vendor": "Universal Solder (CANADUINO)", "country": "CA (Windsor, ON)",
         "url": "https://www.universal-solder.ca/"},
    ],
    "datasheet": {
        "url": "https://www.microchip.com/en-us/product/ATmega328P",
        "file": "catalogue/datasheets/board-nano-atmega328p.html",
        "key_constraints": {
            "per_pin_ma": "40 abs max, 20 recommended",
            "total_io_ma": 200,
            "vcc": "5 V",
            "design_note": "clone boards vary in regulator and CH340 vs FT232 USB; the 5 V rail budget depends on "
                           "the USB source",
        },
    },
}


def _board():
    board = json.loads(BOARD_FILE.read_text())
    assert isinstance(board, dict), "catalogue/boards/board-nano.json is not one object"
    return board


def test_dims_come_from_the_boards_own_bbox():
    board = _board()
    dims, bbox = board.get("dims"), board["mech"]["bbox"]
    assert isinstance(dims, dict) and set(dims) == {"d", "l", "zone"}, "dims is not {d, l, zone}"
    d, l = dims["d"], dims["l"]
    for v in (d, l):
        assert isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0, f"dims holds {v!r}"
    assert isinstance(dims["zone"], str) and dims["zone"].strip(), "dims has no zone"
    fits = False
    for i in range(3):
        a, b = [bbox[k] for k in range(3) if k != i]
        fits = fits or (abs(l - bbox[i]) <= TOL and max(a, b) - TOL <= d <= math.hypot(a, b) + TOL)
    assert fits, f"dims d={d} l={l} is not a cylinder around its bbox {bbox}"


def test_access_uses_the_shared_words_and_the_usb_port_needs_a_cable():
    access = _board().get("access")
    assert isinstance(access, list) and access, "access is not a non-empty list"
    for word in access:
        assert isinstance(word, str) and word in ACCESS, f"access uses {word!r}"
    assert len(set(access)) == len(access), "access repeats a word"
    assert "cable" in access, f"the board has a USB port, so it needs cable; it lists {access}"
    assert "none" not in access, f"access mixes none with {access}"
    assert set(access) != ACCESS - {"none"}, "access lists every kind there is"


def test_datasheet_is_claimed_only_where_a_datasheet_is_there_to_read():
    board = _board()
    assert board.get("mountSource") in ("judged", "datasheet"), f"mountSource is {board.get('mountSource')!r}"
    if board["mountSource"] == "datasheet":
        sheets = [f for f in DATASHEETS.glob("board-nano*") if f.is_file()] if DATASHEETS.is_dir() else []
        assert sheets, "mountSource is datasheet but catalogue/datasheets/ holds no file for board-nano"


def test_mount_is_still_the_string_the_tray_reads():
    assert _board().get("mount") == "breadboard"


def test_no_existing_field_changed_and_no_other_field_was_added():
    board = _board()
    assert set(board) == set(BEFORE) | NEW, f"fields are {sorted(board)}"
    for key, value in BEFORE.items():
        assert board[key] == value, f"{key} changed"
