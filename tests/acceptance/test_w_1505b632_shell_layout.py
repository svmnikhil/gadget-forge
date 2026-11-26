"""W-1505b632: forge/shell_layout.py packs a design's parts into two or three candidate packings.

The interface this test fixes:

  pack(parts, clearance_mm=2.0) -> list of two or three packings. Pure code: no model, no network.
      parts: catalogue entries (dicts with partId, dims {d, l, zone}, mount [..], access [..]).
      Raises ValueError (or a subclass) naming the part and the missing field when a part has no dims,
      no mount or no access. Nothing is guessed.

  A packing is a dict:
      name          a short word for the arrangement (in_line, stacked, side_by_side ...), different in each
      clearance_mm  the clearance used
      envelope      {width_mm, depth_mm, height_mm}: the outer box, from (0, 0, 0) to (width, depth, height)
                    along x, y, z. It is the bounding box of the parts grown by clearance_mm on every side.
      parts         one per input part: {partId, min [x, y, z], max [x, y, z], axis 'x'|'y'|'z', mount}
                    min/max are the part's axis-aligned box in mm; a part is a cylinder of diameter d and
                    length l lying along axis. mount is one of the part's catalogue mount methods.
      openings      {partId, access, face, width_mm, height_mm, centre [x, y, z]} for each part whose access
                    is touch, light_out, light_in, cable or airflow. face is one of +x -x +y -y +z -z;
                    centre is a point on that outer face, in front of the part.
      service       {partId, face} for each part whose access includes service.

  render(packing, path) -> writes a massing PNG of the packing at path and returns the path.
"""
import copy
import importlib
import itertools
import json
import socket
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CATALOGUE = {p["partId"]: p for p in json.loads((REPO / "catalogue" / "parts.json").read_text())}

# The desk light's parts that have dims in the catalogue. pot-10k has none and must be refused (below).
DESK_LIGHT = ["led-xpl-hi", "drv-cc-1a5", "sw-latch-8mm", "fuse-poly-2a", "psu-usb-5v"]
OPENING_KINDS = {"touch", "light_out", "light_in", "cable", "airflow"}
FACES = ["+x", "-x", "+y", "-y", "+z", "-z"]
EPS = 1e-3


def _sl():
    return importlib.import_module("forge.shell_layout")


def _entries(ids):
    return [copy.deepcopy(CATALOGUE[i]) for i in ids]


def _env(packing):
    e = packing["envelope"]
    return [float(e["width_mm"]), float(e["depth_mm"]), float(e["height_mm"])]


def _placed(packing):
    return {p["partId"]: p for p in packing["parts"]}


def _boxes_overlap(lo_a, hi_a, lo_b, hi_b):
    return all(lo_a[k] < hi_b[k] - EPS and lo_b[k] < hi_a[k] - EPS for k in range(3))


def _way_out_is_clear(packing, pid, face):
    """Nothing else sits between the part and the outer face it is reached through."""
    assert face in FACES, f"{pid}: face {face!r} is not one of {FACES}"
    env, placed = _env(packing), _placed(packing)
    me = placed[pid]
    i = "xyz".index(face[1])
    lo, hi = [float(v) for v in me["min"]], [float(v) for v in me["max"]]
    if face[0] == "+":
        lo[i], hi[i] = float(me["max"][i]), env[i]
    else:
        lo[i], hi[i] = 0.0, float(me["min"][i])
    for other_id, other in placed.items():
        if other_id == pid:
            continue
        assert not _boxes_overlap(lo, hi, other["min"], other["max"]), (
            f"{packing['name']}: {other_id} sits between {pid} and the {face} face")


def _check_packing(packing, entries, clearance):
    name = packing["name"]
    assert isinstance(name, str) and name.strip()
    assert float(packing["clearance_mm"]) == pytest.approx(clearance)
    env = _env(packing)
    assert all(v > 0 for v in env)
    by_id = {e["partId"]: e for e in entries}

    # every part placed exactly once, at its catalogue size
    assert sorted(p["partId"] for p in packing["parts"]) == sorted(by_id), f"{name}: parts placed are not the parts given"
    for p in packing["parts"]:
        pid, dims = p["partId"], by_id[p["partId"]]["dims"]
        assert p["axis"] in ("x", "y", "z"), f"{name}: {pid} has axis {p['axis']!r}"
        assert len(p["min"]) == 3 and len(p["max"]) == 3
        a = "xyz".index(p["axis"])
        for k in range(3):
            want = dims["l"] if k == a else dims["d"]
            got = float(p["max"][k]) - float(p["min"][k])
            assert got == pytest.approx(want, abs=EPS), f"{name}: {pid} is {got} mm along {'xyz'[k]}, catalogue says {want}"
        # inside the envelope with the stated clearance
        for k in range(3):
            assert float(p["min"][k]) >= clearance - EPS, f"{name}: {pid} is closer than {clearance} mm to the envelope"
            assert float(p["max"][k]) <= env[k] - clearance + EPS, f"{name}: {pid} is closer than {clearance} mm to the envelope"
        # the mount is one the catalogue allows
        assert isinstance(p["mount"], str) and p["mount"] in by_id[pid]["mount"], (
            f"{name}: {pid} is mounted by {p['mount']!r}; the catalogue allows {by_id[pid]['mount']}")

    # the envelope is the parts' bounding box grown by the clearance, no bigger
    for k in range(3):
        assert min(float(p["min"][k]) for p in packing["parts"]) == pytest.approx(clearance, abs=EPS), (
            f"{name}: the envelope is loose along {'xyz'[k]}")
        assert max(float(p["max"][k]) for p in packing["parts"]) == pytest.approx(env[k] - clearance, abs=EPS), (
            f"{name}: the envelope is loose along {'xyz'[k]}")

    # no two parts overlap
    for a, b in itertools.combinations(packing["parts"], 2):
        assert not _boxes_overlap(a["min"], a["max"], b["min"], b["max"]), (
            f"{name}: {a['partId']} and {b['partId']} overlap")

    # openings: one for every part that needs one, on an outer face, in front of the part, nothing in the way
    placed = _placed(packing)
    needs_opening = {pid for pid, e in by_id.items() if set(e["access"]) & OPENING_KINDS}
    assert {o["partId"] for o in packing["openings"]} == needs_opening, (
        f"{name}: openings are for {sorted(o['partId'] for o in packing['openings'])}, needed for {sorted(needs_opening)}")
    for o in packing["openings"]:
        pid, face = o["partId"], o["face"]
        assert o["access"] in set(by_id[pid]["access"]) & OPENING_KINDS, f"{name}: {pid} opening is for {o['access']!r}"
        assert face in FACES, f"{name}: {pid} opening is on {face!r}"
        i = "xyz".index(face[1])
        others = [k for k in range(3) if k != i]
        centre = [float(v) for v in o["centre"]]
        assert len(centre) == 3
        assert centre[i] == pytest.approx(env[i] if face[0] == "+" else 0.0, abs=EPS), (
            f"{name}: {pid} opening is not on the outer {face} face")
        for k in others:
            assert float(placed[pid]["min"][k]) - EPS <= centre[k] <= float(placed[pid]["max"][k]) + EPS, (
                f"{name}: {pid} opening is not in front of the part")
        w, h = float(o["width_mm"]), float(o["height_mm"])
        assert w > 0 and h > 0, f"{name}: {pid} opening has no size"
        face_size = sorted(env[k] for k in others)
        assert sorted([w, h])[0] <= face_size[0] + EPS and sorted([w, h])[1] <= face_size[1] + EPS, (
            f"{name}: {pid} opening {w} x {h} is bigger than the {face} face")
        _way_out_is_clear(packing, pid, face)

    # service access: exactly the parts that need it, each through a face nothing blocks
    needs_service = {pid for pid, e in by_id.items() if "service" in e["access"]}
    assert sorted(s["partId"] for s in packing["service"]) == sorted(needs_service), (
        f"{name}: service lists {[s['partId'] for s in packing['service']]}, needed for {sorted(needs_service)}")
    for s in packing["service"]:
        _way_out_is_clear(packing, s["partId"], s["face"])


def _check_set(packings, entries, clearance):
    assert isinstance(packings, list) and 2 <= len(packings) <= 3, "two or three packings, no more, no fewer"
    for packing in packings:
        _check_packing(packing, entries, clearance)
    names = [p["name"] for p in packings]
    assert len(set(names)) == len(names), f"packings share a name: {names}"
    # really different arrangements: no two have the same outer box, even turned around
    for a, b in itertools.combinations(packings, 2):
        ea, eb = sorted(_env(a)), sorted(_env(b))
        assert any(abs(x - y) > 0.5 for x, y in zip(ea, eb)), (
            f"{a['name']} and {b['name']} have the same envelope {ea}: not a different arrangement")


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("shell_layout opened a network socket")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def test_the_desk_light_parts_are_in_the_catalogue_with_dims_mount_and_access():
    for pid in DESK_LIGHT:
        e = CATALOGUE[pid]
        assert e.get("dims") and e.get("mount") and e.get("access"), f"{pid} lacks dims, mount or access"
    assert any(set(CATALOGUE[p]["access"]) & OPENING_KINDS for p in DESK_LIGHT)


def test_the_desk_light_packs_two_or_three_ways(no_network):
    entries = _entries(DESK_LIGHT)
    packings = _sl().pack(_entries(DESK_LIGHT))
    clearance = float(packings[0]["clearance_mm"])
    assert clearance == pytest.approx(2.0), "the default clearance is 2 mm"
    _check_set(packings, entries, clearance)
    for packing in packings:
        assert packing["service"] == [], "no desk light part needs service"
        assert {o["partId"] for o in packing["openings"]} == {"led-xpl-hi", "sw-latch-8mm", "psu-usb-5v"}
        kinds = {o["partId"]: o["access"] for o in packing["openings"]}
        assert kinds == {"led-xpl-hi": "light_out", "sw-latch-8mm": "touch", "psu-usb-5v": "cable"}


def test_a_different_clearance_is_stated_and_kept(no_network):
    entries = _entries(DESK_LIGHT)
    packings = _sl().pack(_entries(DESK_LIGHT), clearance_mm=3.5)
    _check_set(packings, entries, 3.5)
    tight = _sl().pack(_entries(DESK_LIGHT), clearance_mm=1.0)
    for name in {p["name"] for p in packings} & {p["name"] for p in tight}:
        big = next(p for p in packings if p["name"] == name)
        small = next(p for p in tight if p["name"] == name)
        assert all(b > s for b, s in zip(_env(big), _env(small))), f"{name}: more clearance did not grow the envelope"


def test_a_part_that_needs_service_is_listed_with_a_clear_face(no_network):
    ids = DESK_LIGHT + ["bat-18650-holder"]
    entries = _entries(ids)
    packings = _sl().pack(_entries(ids))
    _check_set(packings, entries, float(packings[0]["clearance_mm"]))
    for packing in packings:
        assert [s["partId"] for s in packing["service"]] == ["bat-18650-holder"]
        assert "bat-18650-holder" not in {o["partId"] for o in packing["openings"]}


def test_the_order_of_the_parts_given_and_other_catalogue_parts_still_pack(no_network):
    ids = ["ldr-gl5528", "led-5mm-warm", "npn-2n3904", "res-tht", "sw-latch-8mm"]
    entries = _entries(ids)
    packings = _sl().pack(_entries(ids))
    _check_set(packings, entries, float(packings[0]["clearance_mm"]))
    for packing in packings:
        kinds = {o["partId"]: o["access"] for o in packing["openings"]}
        assert kinds == {"ldr-gl5528": "light_in", "led-5mm-warm": "light_out", "sw-latch-8mm": "touch"}


def test_the_same_parts_give_the_same_packings_and_the_input_is_left_alone():
    given = _entries(DESK_LIGHT)
    before = copy.deepcopy(given)
    first = _sl().pack(given)
    assert given == before, "pack changed the parts it was given"
    second = _sl().pack(_entries(DESK_LIGHT))
    assert json.dumps(first, sort_keys=True, default=str) == json.dumps(second, sort_keys=True, default=str)


def test_each_packing_renders_to_a_real_png(tmp_path, no_network):
    from PIL import Image
    sl = _sl()
    packings = sl.pack(_entries(DESK_LIGHT))
    assert len(packings) >= 2
    seen = []
    for n, packing in enumerate(packings):
        target = tmp_path / "renders" / f"packing-{n}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        out = sl.render(packing, target)
        assert Path(out) == target and target.is_file(), f"{packing['name']}: no render at the path asked for"
        data = target.read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 500, f"{packing['name']}: not a PNG"
        with Image.open(target) as im:
            im.load()
            assert im.format == "PNG"
            assert im.width >= 200 and im.height >= 150, f"{packing['name']}: render is only {im.size}"
            colours = im.convert("RGB").getcolors(maxcolors=1 << 24)
            assert colours and len(colours) >= 3, f"{packing['name']}: the render is blank"
            seen.append(im.convert("RGB").tobytes())
    for a, b in itertools.combinations(range(len(seen)), 2):
        assert seen[a] != seen[b], "two different packings rendered to the same picture"


def _refused(entries, pid, field):
    with pytest.raises(ValueError) as e:
        _sl().pack(entries)
    said = str(e.value)
    assert pid in said, f"the refusal does not name {pid}: {said!r}"
    assert field in said, f"the refusal does not say {field} is missing: {said!r}"
    for other in entries:
        if other["partId"] != pid:
            assert other["partId"] not in said, f"the refusal also names {other['partId']}, which is fine: {said!r}"


def test_a_part_with_no_dims_is_refused_by_name():
    assert "dims" not in CATALOGUE["pot-10k"], "pot-10k gained dims; pick another part without them"
    _refused(_entries(DESK_LIGHT + ["pot-10k"]), "pot-10k", "dims")


@pytest.mark.parametrize("field", ["mount", "access"])
@pytest.mark.parametrize("how", ["absent", "empty"])
def test_a_part_with_no_mount_or_access_is_refused_by_name(field, how):
    entries = _entries(DESK_LIGHT)
    victim = next(e for e in entries if e["partId"] == "drv-cc-1a5")
    if how == "absent":
        del victim[field]
    else:
        victim[field] = []
    _refused(entries, "drv-cc-1a5", field)


def test_a_part_with_half_its_dims_is_refused_by_name():
    entries = _entries(DESK_LIGHT)
    victim = next(e for e in entries if e["partId"] == "fuse-poly-2a")
    del victim["dims"]["l"]
    _refused(entries, "fuse-poly-2a", "dims")
