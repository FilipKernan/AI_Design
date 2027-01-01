import numpy as np
import pytest
import trimesh
from build123d import Box, Compound, Cylinder, Pos, Sphere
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


def overlapping_trimesh():
    return trimesh.util.concatenate([box((10, 10, 10), (0, 0, 0)), box((10, 10, 10), (5, 0, 0))])


@pytest.mark.parametrize("body", [Compound([Box(10, 10, 10), Pos(5, 0, 0) * Box(10, 10, 10)]), overlapping_trimesh()],
                         ids=["build123d", "trimesh"])
def test_overlapping_solids_in_one_input_are_joined(body):  # H1
    result = build(Recipe("pair", body))
    assert result.report.verdict == Verdict.PASS, str(result.report)
    assert result.mesh.volume == pytest.approx(1500, rel=1e-6)


def test_a_hollow_input_stays_hollow():
    hollow = trimesh.boolean.difference([box((20, 20, 20), (0, 0, 0)), box((5, 5, 5), (0, 0, 0))], engine="manifold")
    assert build(Recipe("hollow", hollow)).mesh.volume == pytest.approx(8000 - 125)


def test_an_inside_out_part_beside_a_good_one_is_refused():
    wrong = box((10, 10, 10), (30, 0, 0))
    wrong.invert()
    with pytest.raises(ValueError, match="inside out"):
        Recipe("mixed", trimesh.util.concatenate([box((10, 10, 10), (0, 0, 0)), wrong]))


@pytest.mark.parametrize("field", ["cutters", "keep_out"])
def test_a_shape_that_removes_nothing_is_warned_about(field):  # H2
    result = build(Recipe("plain", box((20, 20, 20), (0, 0, 0)), **{field: [box((5, 5, 5), (100, 0, 0))]}))
    found, = result.report.diagnostics
    assert result.mesh is not None and found.code == "H006" and found.source == f"{field}[0]" and found.fix


def test_a_sealed_cavity_is_warned_about():  # H3
    result = build(Recipe("void", Box(20, 20, 20), keep_out=[Box(5, 5, 5)]))
    found, = result.report.diagnostics
    assert result.mesh is not None and found.code == "H007" and found.fix


def test_a_recipe_file_that_breaks_does_not_leave_its_old_mesh(tmp_path):  # H4
    part, out = tmp_path / "part.py", tmp_path / "out"
    part.write_text("import trimesh\nfrom organicpart.part import Recipe\n"
                    "part = Recipe('block', trimesh.creation.box((10, 10, 10)))\n")
    other = tmp_path / "other.py"
    other.write_text(part.read_text().replace("'block'", "'keep'"))
    assert main([str(part), "-o", str(out)]) == 0 and main([str(other), "-o", str(out)]) == 0
    part.write_text("this is not python")
    assert main([str(part), "-o", str(out)]) == 2
    assert not (out / "block.stl").exists() and (out / "keep.stl").exists()


def test_a_tolerance_too_small_to_mesh_is_refused():  # H5
    with pytest.raises(ValueError, match="tol"):
        Recipe("tiny", Sphere(10), tol=1e-9)


def test_two_files_of_the_same_name_keep_each_others_meshes(tmp_path):  # H8
    out = tmp_path / "out"
    for side in ("left", "right"):
        (tmp_path / side).mkdir()
        (tmp_path / side / "part.py").write_text("import trimesh\nfrom organicpart.part import Recipe\n"
                                                 f"part = Recipe('{side}', trimesh.creation.box((10, 10, 10)))\n")
        assert main([str(tmp_path / side / "part.py"), "-o", str(out)]) == 0
    assert (out / "left.stl").exists() and (out / "right.stl").exists()
    (tmp_path / "left" / "part.py").write_text("this is not python")
    assert main([str(tmp_path / "left" / "part.py"), "-o", str(out)]) == 2
    assert not (out / "left.stl").exists() and (out / "right.stl").exists()


@pytest.mark.parametrize("inside", [Box(30, 2, 2), Sphere(3)], ids=["a bar through it", "a ball inside it"])
def test_a_solid_in_another_solids_cavity_is_kept(inside):  # H9
    result = build(Recipe("c", Compound([Box(20, 20, 20) - Box(16, 16, 16), inside])))
    if inside.volume < 200:  # the ball floats free, which is two pieces, not a silent loss
        assert result.report.verdict == Verdict.FAIL and "2 pieces" in str(result.report)
    else:  # the bar joins the walls: shell 3904 + bar 120 - the 16 they share
        assert result.mesh.volume == pytest.approx(4008, rel=1e-6)
