import numpy as np
import pytest
import trimesh
from build123d import Cylinder, Pos
from cadcore.report import Verdict

from organicpart.cli import main
from organicpart.part import Recipe, build


def blob():
    """A lumpy body 60 mm across and 12 mm thick, flat underneath."""
    body = trimesh.creation.icosphere(subdivisions=4, radius=1)
    body.apply_scale((30, 20, 6))
    return body


def box(size, centre):
    return trimesh.creation.box(size, trimesh.transformations.translation_matrix(centre))


def bearing_arm(**change):
    given = {"body": blob(), "keep_in": [Pos(0, 0, 0) * Cylinder(15, 7)],
             "keep_out": [box((8, 8, 30), (22, 0, 0))], "cutters": [Cylinder(11, 40)], **change}
    return Recipe("arm", **given)


def wall_radius(mesh, around=11.0):
    """The nearest and farthest the hole's wall comes to its axis, sampled all over the surface."""
    points, _ = trimesh.sample.sample_surface(mesh, 200_000, seed=0)
    radius = np.linalg.norm(points[:, :2], axis=1)
    wall = radius[(radius < around + 0.5) & (np.abs(points[:, 2]) < 2)]
    return wall.min(), wall.max()


def test_the_result_is_one_watertight_body():
    result = build(bearing_arm())
    assert result.report.verdict == Verdict.PASS, str(result.report)
    assert result.mesh.is_volume and len(result.mesh.split()) == 1


def test_a_22_mm_bearing_seat_measures_within_002_mm():
    low, high = wall_radius(build(bearing_arm()).mesh)
    assert 2 * low == pytest.approx(22, abs=0.02) and 2 * high == pytest.approx(22, abs=0.02)


def test_pads_are_solid_and_spaces_are_empty():
    mesh = build(bearing_arm()).mesh
    assert mesh.contains([(13, 0, 3)])[0]      # pad, above the body's own surface there
    assert not mesh.contains([(22, 0, 0)])[0]  # keep out
    assert not mesh.contains([(0, 0, 0)])[0]   # cutter


def test_the_result_passes_printcheck():
    from printcheck import check

    report = check(build(bearing_arm()).mesh, "bambu_p1p", "petg")
    assert report.ok, str(report)


def test_a_part_cut_in_two_fails_and_says_so():
    result = build(bearing_arm(keep_out=[box((3, 80, 30), (20, 0, 0))]))
    assert result.report.verdict == Verdict.FAIL and "2 pieces" in str(result.report) and result.mesh is None


def test_a_pad_and_a_space_that_overlap_are_a_conflict():
    result = build(bearing_arm(keep_out=[box((8, 8, 30), (14, 0, 0))]))
    assert result.report.verdict == Verdict.FAIL and "H002" in [d.code for d in result.report.diagnostics]


def test_an_open_input_is_named():
    body = blob()
    body.update_faces(np.arange(len(body.faces) - 1))
    result = build(bearing_arm(body=body))
    assert result.report.verdict == Verdict.FAIL and "body" in str(result.report) and result.mesh is None


@pytest.mark.parametrize("change,says", [({"tol": 0}, "tol"), ({"tol": float("nan")}, "tol"),
                                         ({"cutters": [5]}, "cutters")])
def test_bad_input_is_refused(change, says):
    with pytest.raises((ValueError, TypeError), match=says):
        bearing_arm(**change)


def test_command_line_writes_the_mesh_only_when_it_passes(tmp_path, capsys):
    good = tmp_path / "good.py"
    good.write_text("import trimesh\nfrom organicpart.part import Recipe\n"
                    "part = Recipe('block', trimesh.creation.box((10, 10, 10)))\n")
    assert main([str(good), "-o", str(tmp_path / "out")]) == 0 and (tmp_path / "out" / "block.stl").exists()
    bad = tmp_path / "bad.py"
    bad.write_text("import trimesh\nfrom organicpart.part import Recipe\n"
                   "part = Recipe('gone', trimesh.creation.box((10, 10, 10)), cutters=[trimesh.creation.box((20, 20, 20))])\n")
    assert main([str(bad), "-o", str(tmp_path / "out")]) == 1 and not (tmp_path / "out" / "gone.stl").exists()
    assert main([str(tmp_path / "none.py")]) == 2
