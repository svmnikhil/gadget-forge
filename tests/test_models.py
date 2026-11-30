"""A part's 3D model is taken as published, scaled to millimetres and stood in the part's own holes, or refused."""
import numpy as np
import pytest
import trimesh

from forge import bench, models
from forge.tray import bench_parts


def test_only_listed_libraries_are_fetched_and_only_step_files_kept(tmp_path):
    with pytest.raises(ValueError, match="allowed list"):
        models.download("https://example.org/part.step", tmp_path / "x.step")
    assert all(u.startswith(models.ALLOWED) for u in models.sources().values())


def test_every_saved_model_stands_with_its_legs_in_the_parts_holes():
    cat = bench_parts()
    assert len(models.records()) >= 8
    for pid, rec in models.records().items():
        mesh = trimesh.load(str(models.DIR / rec["file"]), force="mesh")
        holes = np.array(models.holes_of(cat[pid])) - np.mean(models.holes_of(cat[pid]), axis=0)
        legs = np.array(models._legs(mesh))
        assert len(legs) == len(holes), pid
        assert max(np.min(np.linalg.norm(holes - leg, axis=1)) for leg in legs) <= models.LEG_MISS_MM, pid
        assert mesh.vertices[:, 2].max() == pytest.approx(rec["height_mm"], abs=0.01)
        assert cat[pid]["model"]["rect_mm"] == rec["rect_mm"]                      # the catalogue carries it


def test_a_model_in_inches_is_scaled_and_one_of_the_wrong_part_is_refused():
    cat = bench_parts()
    step = models.DIR / "buzzer-active-5v.step"
    mesh = models.load_step(step)
    inch = mesh.copy()
    inch.apply_scale(1 / 25.4)
    fitted, rec = models.fit(inch, cat["buzzer-active-5v"])
    assert rec["unit"] == "inch" and rec["rect_mm"][2] - rec["rect_mm"][0] == pytest.approx(12.0, abs=0.1)
    none, why = models.fit(mesh, cat["res-tht"])                                  # a buzzer is not a resistor
    assert none is None and "datasheet says" in why
    none, why = models.fit(mesh, {**cat["buzzer-active-5v"], "pins": [{"name": "+", "at": [[0, "same"]]}, {"name": "-", "at": [[9, "same"]]}]})
    assert none is None and "do not reach the part's holes" in why


def test_the_button_is_turned_a_quarter_turn_to_straddle_the_gap_and_the_placer_uses_model_outlines():
    rec = models.records()["btn-tact-6mm"]
    assert rec["turned_deg"] in (90, 270) and rec["legs"] == 4 and rec["leg_miss_mm"] < 1.0
    cat = bench_parts()
    r = bench.body_rect(cat["mosfet-irlz44n"], "top", [20, 21, 22])
    cx, cy = 20 * 2.54, bench.ROW_AT["c"] * 2.54
    m = cat["mosfet-irlz44n"]["model"]["rect_mm"]
    off = (m[1] + m[3]) / 2
    assert off > 0.5                                                              # the tab sits off-centre, as on the real part
    assert r == pytest.approx((cx - 5, cy - off - 2.3, cx + 5, cy - off + 2.3), abs=0.1)   # datasheet size, the model's place
