import asyncio
import json

import numpy as np
import pytest
import trimesh
from build123d import Align, Axis, Box, Cone, Cylinder, Pos, Rot, Sphere, chamfer, export_step

from printcheck import Printer, check, load_filament, load_printer
from printcheck.cli import main

UP = (Align.CENTER, Align.CENTER, Align.MIN)
P1P, MK3 = "bambu_p1p", "prusa_mk3"


def box(x, y, z):
    return Box(x, y, z, align=UP)


def kinds(report, severity=None):
    return {i.check for i in report.issues if severity in (None, i.severity)}


def tee():
    return box(10, 20, 30) + Pos(0, 0, 30) * box(65, 20, 5)


# Overhangs
def test_tee_overhang_area_and_location():
    r = check(tee(), P1P, "pla")
    assert r.overhang_area == pytest.approx(1100, rel=0.01)
    found = [i for i in r.issues if i.check == "overhang"]
    assert len(found) == 2 and all(i.location[2] == pytest.approx(30) for i in found)
    assert sorted(i.location[0] for i in found) == pytest.approx([-18.75, 18.75])


def test_plain_box_is_clean():
    r = check(box(20, 20, 20), P1P, "pla")
    assert r.ok and not r.issues and r.overhang_area == 0


@pytest.mark.parametrize("lean, flagged", [(40, False), (45, False), (50, True)])
def test_overhang_angle_limit(lean, flagged):
    h = 20
    r = check(Cone(10, 10 + h * np.tan(np.radians(lean)), h, align=UP), P1P, "pla")
    assert (r.overhang_area > 0) is flagged


def test_filament_sets_overhang_limit():
    cone = Cone(10, 10 + 20 * np.tan(np.radians(50)), 20, align=UP)
    assert check(cone, P1P, load_filament("pla", max_overhang_angle=55)).overhang_area == 0


# Thickness
@pytest.mark.parametrize("wall, severity", [(0.3, "error"), (0.6, "warning"), (0.8, None), (1.2, None)])
def test_wall_thickness(wall, severity):
    r = check(box(wall, 30, 30), P1P, "pla")
    assert r.min_wall == pytest.approx(wall, abs=0.02)
    assert [i.severity for i in r.issues if i.check == "min_wall"] == ([severity] if severity else [])


def test_nozzle_changes_wall_limit():
    part = box(1.0, 30, 30)
    assert "min_wall" not in kinds(check(part, P1P, "pla"))
    assert "min_wall" in kinds(check(part, P1P, "pla", nozzle_diameter=0.6))


def test_floor_uses_layer_height():
    part = box(30, 30, 0.5)
    assert "min_floor" in kinds(check(part, MK3, "pla", layer_height=0.2))
    assert "min_floor" not in kinds(check(part, MK3, "pla", layer_height=0.1))


def test_thin_wall_on_big_part_is_located():
    part = box(100, 100, 10) + Pos(30, 0, 10) * box(0.6, 8, 8)
    found = [i for i in check(part, P1P, "pla").issues if i.check == "min_wall"]
    assert len(found) == 1
    x, y, z = found[0].location
    assert x == pytest.approx(30, abs=0.1) and abs(y) < 4.1 and 10 < z < 18.1


def test_curved_tube_wall():
    tube = Cylinder(10, 20, align=UP) - Cylinder(9.4, 20, align=UP)
    assert check(tube, P1P, "pla").min_wall == pytest.approx(0.6, abs=0.03)


def test_sharp_edges_are_not_thin_walls():
    part = box(20, 20, 20)
    assert "min_wall" not in kinds(check(chamfer(part.edges(), 1), P1P, "pla"))
    wedge = trimesh.creation.extrude_triangulation(np.array([[0, 0], [20, 0], [0, 20]]), [[0, 1, 2]], 10)
    assert "min_wall" not in kinds(check(wedge, P1P, "pla"))


# Bed fit
def test_oversize_names_axis_and_excess():
    r = check(box(20, 20, 230), MK3, "pla")
    issue = next(i for i in r.issues if i.check == "bed_fit")
    assert not r.ok and not r.bed_fit and "20.0 mm too long in Z" in issue.message
    assert check(box(20, 20, 230), P1P, "pla").bed_fit


def test_rotation_on_bed():
    r = check(box(200, 240, 10), MK3, "pla")
    assert r.bed_fit and any("turned 90" in i.message for i in r.issues)
    r = check(box(300, 10, 10), MK3, "pla")
    assert r.bed_fit and any(i.check == "bed_fit" and 0 < i.value < 90 for i in r.issues)


def test_p1p_excluded_corner():
    assert not check(box(20, 20, 253), P1P, "pla").bed_fit
    assert not check(box(256, 256, 5), P1P, "pla").bed_fit
    assert check(box(238, 256, 5), P1P, "pla").bed_fit
    assert check(box(256, 256, 5), Printer("open bed", (256, 256, 256)), "pla").bed_fit


# Printer and filament inputs
def test_filament_and_printer_limits():
    assert "filament" in kinds(check(box(20, 20, 20), P1P, "abs"), "warning")
    hot = {"name": "PEEK", "density": 1.3, "nozzle_temp": 400, "bed_temp": 130}
    assert [i.check for i in check(box(20, 20, 20), P1P, hot).issues if i.severity == "error"] == ["filament"] * 2
    assert "layer_height" in kinds(check(box(20, 20, 20), P1P, "pla", layer_height=0.4), "error")


def test_mass_uses_density():
    assert check(box(10, 10, 10), P1P, "pla").solid_mass_g == pytest.approx(1.24)
    assert check(box(10, 10, 10), P1P, "petg").solid_mass_g == pytest.approx(1.27)


def test_custom_yaml_profile(tmp_path):
    f = tmp_path / "mini.yaml"
    f.write_text("name: Mini\nbuild_volume: [100, 100, 100]\n")
    assert load_printer(f).nozzle_diameter == 0.4
    assert not check(box(20, 20, 120), f, "pla").bed_fit


def test_bad_inputs_are_explained():
    with pytest.raises(ValueError, match="Built in: bambu_p1p, prusa_mk3"):
        load_printer("ender")
    with pytest.raises(ValueError, match="Unknown filament setting: colour"):
        load_filament("pla", colour="red")
    with pytest.raises(ValueError, match="nozzle_diameter"):
        load_printer(P1P, nozzle_diameter=-1)


# Files, repeatability, command line, MCP
def test_step_and_stl_match(tmp_path):
    export_step(tee(), str(tmp_path / "t.step"))
    a = check(tmp_path / "t.step", P1P, "pla")
    assert a.overhang_area == pytest.approx(1100, rel=0.01)
    assert a.to_dict() == check(tmp_path / "t.step", P1P, "pla").to_dict()


def test_open_mesh_is_an_error():
    m = trimesh.creation.box((20, 20, 20))
    m.update_faces(np.arange(len(m.faces)) != 0)
    assert "mesh" in kinds(check(m, P1P, "pla"), "error")


def test_input_mesh_is_unchanged():
    m = trimesh.creation.box((20, 20, 20))
    before = m.vertices.copy()
    check(m, P1P, "pla")
    assert np.array_equal(before, m.vertices)


def test_cli(tmp_path, capsys):
    f = tmp_path / "wall.stl"
    trimesh.creation.box((0.3, 30, 30)).export(f)
    assert main([str(f), "-p", P1P, "-f", "pla", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["min_wall"] == pytest.approx(0.3, abs=0.02)
    assert main([str(f), "-p", "nope", "-f", "pla"]) == 2


def test_mcp_tool(tmp_path):
    from printcheck.mcp_server import server

    f = tmp_path / "wall.stl"
    trimesh.creation.box((0.6, 30, 30)).export(f)
    assert {t.name for t in asyncio.run(server.list_tools())} == {"check_print", "list_profiles"}
    out = str(asyncio.run(server.call_tool("check_print", {"part_path": str(f), "printer": MK3, "filament": "petg"})))
    assert "min_wall" in out and "Prusa" in out


# Bridges
def arch(span):
    """Two walls with a roof across the gap."""
    return box(span + 10, 20, 25) - Pos(0, 0, 0) * box(span, 20, 20)


@pytest.mark.parametrize("span, bridged", [(8, True), (15, False)])
def test_bridge_span(span, bridged):
    r = check(arch(span), P1P, "pla")
    assert (r.bridge_area if bridged else r.overhang_area) == pytest.approx(span * 20, rel=0.01)
    assert (r.overhang_area == 0) is bridged


def test_filament_sets_bridge_limit():
    assert check(arch(15), P1P, load_filament("pla", max_bridge=20)).overhang_area == 0


def test_shelf_is_never_a_bridge():
    shelf = box(10, 20, 30) + Pos(7, 0, 25) * box(4, 20, 5)  # sticks out 4 mm, held on one side
    r = check(shelf, P1P, "pla")
    assert r.overhang_area == pytest.approx(80, rel=0.01) and r.bridge_area == 0


@pytest.mark.parametrize("diameter, bridged", [(3.4, True), (23, False)])
def test_sideways_hole(diameter, bridged):
    r = check(box(60, 5, 50) - Pos(0, 0, 25) * Rot(90, 0, 0) * Cylinder(diameter / 2, 20), P1P, "pla")
    assert (r.overhang_area == 0) is bridged and (r.bridge_area > 0) is bridged


# Orientation
def test_better_orientation_removes_overhang():
    r = check(tee(), P1P, "pla")
    assert r.better_rotation is not None
    x, y, z = r.better_rotation
    from printcheck.geometry import to_mesh

    mesh = to_mesh(tee())  # apply the reported rotation as documented
    mesh.apply_transform(trimesh.transformations.euler_matrix(*np.radians([x, y, z]), "sxyz"))
    assert check(mesh, P1P, "pla").overhang_area < 0.3 * r.overhang_area


def test_no_orientation_advice_when_clean():
    assert check(box(20, 20, 20), P1P, "pla").better_rotation is None


# Slicing
@pytest.fixture
def slicer():
    from printcheck.slicer import find_slicer

    try:
        return find_slicer()
    except RuntimeError:
        pytest.skip("PrusaSlicer not installed")


def test_slice_weights(slicer):
    solid = check(box(20, 20, 20), MK3, "pla", slice=True, infill=100)
    assert solid.slice["filament_g"] == pytest.approx(solid.solid_mass_g, rel=0.08)
    assert solid.slice["support_g"] == 0 and solid.slice["time_min"] is None
    assert check(tee(), MK3, "pla", slice=True).slice["support_g"] > 1


def test_slice_time_needs_config(slicer, tmp_path):
    f = tmp_path / "mine.ini"
    f.write_text("perimeter_speed = 45\ninfill_speed = 80\n")
    assert check(box(20, 20, 20), MK3, "pla", slice=True, slicer_config=f).slice["time_min"] > 1


def test_missing_slicer_is_explained(monkeypatch):
    monkeypatch.setenv("PRINTCHECK_SLICER", "/nowhere/slicer")
    with pytest.raises(RuntimeError, match="PrusaSlicer not found"):
        check(box(20, 20, 20), MK3, "pla", slice=True)


def test_inside_out_mesh_is_an_error():
    m = trimesh.creation.box((0.2, 30, 30))
    m.invert()
    r = check(m, P1P, "pla")
    assert not r.ok and "mesh" in kinds(r, "error")


def test_3mf_reader_is_installed_with_the_package():
    from importlib.metadata import requires

    assert any(line.startswith("lxml") and "extra" not in line for line in requires("printcheck"))


def test_one_inside_out_body_among_good_ones_is_an_error():
    good = trimesh.creation.box((20, 20, 20))
    bad = trimesh.creation.box((0.2, 10, 10))
    bad.apply_translation((30, 0, 0))
    bad.invert()
    r = check(trimesh.util.concatenate([good, bad]), P1P, "pla")
    assert "mesh" in kinds(r, "error")


def test_a_hollow_part_is_not_called_inside_out():
    inner = trimesh.creation.box((14, 14, 14))
    inner.invert()
    r = check(trimesh.util.concatenate([trimesh.creation.box((20, 20, 20)), inner]), P1P, "pla")
    assert "mesh" not in kinds(r, "error")


@pytest.mark.parametrize("shape", ["sphere", "cone", "rounded box"])
def test_a_valid_curved_part_is_not_said_to_have_holes(shape):
    from build123d import Box, Cone, Sphere, fillet

    part = {"sphere": lambda: Sphere(10), "cone": lambda: Cone(10, 0, 20),
            "rounded box": lambda: fillet(Box(20, 20, 10).edges(), 2)}[shape]()
    assert "mesh" not in kinds(check(part, P1P, "pla"), "error")
