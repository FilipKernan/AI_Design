import json

import numpy as np
import pytest
from cadcore.report import Verdict

from loadform.cli import main
from loadform.study import Load, Region, Study, compliance, optimize, unsupported

ROOT = Region((0, 0, 0), (0, 5, 20))       # the wall the cantilever hangs from
TIP = Region((40, 0, 0), (40, 5, 2))       # the bottom edge of the far end


def cantilever(**change):
    given = {"size": (40, 5, 20), "cell": 1.0, "fixed": [ROOT], "loads": [Load(TIP, (0, 0, -10))],
             "e_mpa": 2000, "filament": "petg", "fraction": 0.4, "iterations": 30, **change}
    return Study("arm", **given)


@pytest.fixture(scope="module")
def arm():
    return optimize(cantilever())


def test_the_result_is_one_watertight_body_of_about_the_asked_volume(arm):
    assert arm.report.verdict == Verdict.PASS, str(arm.report)
    assert arm.mesh.is_volume and len(arm.mesh.split()) == 1
    assert arm.mesh.volume == pytest.approx(0.4 * 4000, rel=0.15)
    low, high = arm.mesh.bounds
    assert (low >= -0.5001).all() and (high <= (40.5, 5.5, 20.5)).all()


def test_it_is_far_stiffer_than_a_slab_of_the_same_weight(arm):
    slab = np.zeros_like(arm.density)
    slab[:, :, :8] = 1  # 40 % of the height, solid
    assert compliance(cantilever(), arm.density) < 0.4 * compliance(cantilever(), slab)


def test_pads_stay_solid_and_spaces_stay_empty():
    pad, space = Region((15, 0, 8), (20, 5, 12)), Region((25, 0, 6), (30, 5, 14))
    result = optimize(cantilever(keep_in=[pad], keep_out=[space]))
    assert result.mesh is not None, str(result.report)
    assert (result.density[15:20, :, 8:12] == 1).all() and (result.density[25:30, :, 6:14] == 0).all()


def test_unsupported_cells_are_counted():
    solid = np.zeros((7, 1, 3), bool)
    solid[0, 0, :] = True          # a post standing on the bed
    solid[1, 0, 1] = True          # 45 degrees off the post's foot: fine
    solid[3, 0, 2] = True          # in mid-air, unless the print is upside down
    solid[6, 0, 0] = True          # on the bed, unless the print is upside down
    assert unsupported(solid, "+z", 45) == 1
    assert unsupported(solid, "-z", 45) == 1


def test_the_overhang_limit_removes_what_would_need_support(arm):
    free = optimize(cantilever(overhang_limit=False))
    assert unsupported(arm.density >= 0.5, "+z", 45) < 0.2 * unsupported(free.density >= 0.5, "+z", 45) + 1


@pytest.mark.parametrize("change,says", [
    ({"fraction": 0}, "fraction"), ({"e_mpa": -1}, "e_mpa"), ({"cell": 3}, "whole number"), ({"fixed": []}, "fixed"),
    ({"loads": []}, "load"), ({"up": "z"}, "up"), ({"cell": 0.2}, "cells"), ({"filament": "wood"}, "wood"),
    ({"loads": [Load(Region((90, 0, 0), (91, 1, 1)), (0, 0, -1))]}, "no point"),
    ({"keep_out": [TIP]}, "keep_out"), ({"keep_out": [Region((38, 0, 0), (40, 5, 3))]}, "inside keep_out"),
])
def test_bad_input_is_refused(change, says):
    with pytest.raises(ValueError, match=says):
        cantilever(**change)


def test_a_part_that_cannot_reach_its_support_fails():
    result = optimize(cantilever(keep_out=[Region((10, 0, 0), (14, 5, 20))], iterations=3))
    assert result.report.verdict == Verdict.FAIL and result.mesh is None
    assert "T001" in [d.code for d in result.report.diagnostics]


def test_command_line_writes_the_mesh_only_when_it_passes_and_prints_clean_json(tmp_path, capsys):
    text = ("from loadform.study import Load, Region, Study\n"
            "s = Study('{name}', size=(8, 2, 4), cell=1.0, fixed=[Region((0, 0, 0), (0, 2, 4))],\n"
            "          loads=[Load(Region((8, 0, 0), (8, 2, 1)), (0, 0, -1))], e_mpa=2000, filament='petg',\n"
            "          fraction=0.8, iterations=30{more})\n")
    good, bad, out = tmp_path / "good.py", tmp_path / "bad.py", tmp_path / "out"
    good.write_text(text.format(name="ok", more=""))
    bad.write_text(text.format(name="cut", more=", keep_out=[Region((3, 0, 0), (5, 2, 4))]"))
    assert main([str(good), "-o", str(out), "--json"]) == 0 and (out / "ok.stl").exists()
    assert json.loads(capsys.readouterr().out)[0]["verdict"] == "pass"
    assert main([str(bad), "-o", str(out)]) == 1 and not (out / "cut.stl").exists()
    assert main([str(tmp_path / "none.py")]) == 2


def test_the_shape_settles_into_solid_and_empty():
    result = optimize(cantilever(iterations=60))
    assert "T004" not in [d.code for d in result.report.diagnostics], str(result.report)
    assert unsupported(result.density >= 0.5, "+z", 45) < 0.01 * (result.density >= 0.5).sum()


def test_large_grids_need_even_sides_for_the_fast_solver():
    assert cantilever(size=(64, 16, 32)).shape == (64, 16, 32)  # 32,768 cells
    with pytest.raises(ValueError, match="even"):
        cantilever(size=(64, 15, 32), loads=[Load(Region((64, 0, 0), (64, 15, 2)), (0, 0, -10))])


def test_an_even_grid_gives_the_same_stiffness_as_an_odd_one_solved_directly():
    def beam(width):
        study = cantilever(size=(16, width, 8), fixed=[Region((0, 0, 0), (0, width, 8))],
                           loads=[Load(Region((16, 0, 0), (16, width, 2)), (0, 0, -float(width)))])
        return compliance(study, np.ones(study.shape)) / width
    assert beam(4) == pytest.approx(beam(5), rel=0.03)


def test_two_files_of_the_same_name_keep_each_others_meshes(tmp_path):  # T1
    out = tmp_path / "out"
    text = ("from loadform.study import Load, Region, Study\n"
            "s = Study('{name}', size=(8, 2, 4), cell=1.0, fixed=[Region((0, 0, 0), (0, 2, 4))],\n"
            "          loads=[Load(Region((8, 0, 0), (8, 2, 1)), (0, 0, -1))], e_mpa=2000, filament='petg',\n"
            "          fraction=0.8, iterations=30)\n")
    for side in ("left", "right"):
        (tmp_path / side).mkdir()
        (tmp_path / side / "part.py").write_text(text.format(name=side))
        assert main([str(tmp_path / side / "part.py"), "-o", str(out)]) == 0
    assert (out / "left.stl").exists() and (out / "right.stl").exists()


@pytest.mark.parametrize("change,says", [
    ({"loads": [Load(TIP, (0, 0, -10)), Load(TIP, (0, 0, 10))]}, "cancel"),                  # T2
    ({"fraction": 0.2, "keep_in": [Region((0, 0, 0), (32, 5, 20))]}, "fraction"),            # T3
    ({"fixed": [Region((0, 0, 0), (0, 0, 0))]}, "spin"),                                     # T4
    ({"fixed": [Region((0, 0, 0), (0, 5, 0))]}, "spin"),
])
def test_review_findings_on_input_are_refused(change, says):
    with pytest.raises(ValueError, match=says):
        cantilever(**change)
