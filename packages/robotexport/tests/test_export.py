import math
import xml.etree.ElementTree as ET

import numpy as np
import pytest
import yaml
from cadcore.joint import RotatingJoint
from cadcore.report import Verdict
from robots import ALUMINIUM, arm, box, four_bar, link, pendulum

import mujoco
import trimesh
from robotexport.cli import main
from robotexport.export import export
from robotexport.model import Closure, Link, Robot, mass_properties


def test_a_10_mm_aluminium_cube_has_the_textbook_inertia():
    mass, centre, inertia = mass_properties(link("cube", (10, 10, 10), (5, 0, 0)))
    assert mass == pytest.approx(0.0027) and centre == pytest.approx((0.005, 0, 0))
    assert inertia == pytest.approx(np.eye(3) * 4.5e-8, abs=1e-15)


def test_a_weighed_print_scales_mass_and_inertia():
    mass, _, inertia = mass_properties(link("cube", (10, 10, 10), (0, 0, 0), measured_mass=1.35))
    assert mass == pytest.approx(0.00135) and inertia[0, 0] == pytest.approx(2.25e-8)


def load(folder, name, kind):
    """Load a written file in MuJoCo. For URDF, add the loop joints from the loop file, as a user must."""
    if kind == "mjcf":
        return mujoco.MjModel.from_xml_path(str(folder / f"{name}.xml"))
    spec = mujoco.MjSpec.from_file(str(folder / f"{name}.urdf"))
    loops = folder / f"{name}.loops.yaml"
    if loops.exists():
        for loop in yaml.safe_load(loops.read_text())["loops"]:
            for point_a, point_b in zip(loop["points_in_a"], loop["points_in_b"]):
                e = spec.add_equality(type=mujoco.mjtEq.mjEQ_CONNECT, objtype=mujoco.mjtObj.mjOBJ_BODY,
                                      name1=loop["link_a"], name2=loop["link_b"])
                e.data[:3] = point_a
    return spec.compile()


def pose(model, **angles):
    data = mujoco.MjData(model)
    for name, degrees in angles.items():
        data.joint(name).qpos = math.radians(degrees)
    mujoco.mj_forward(model, data)
    return data


def test_a_pendulum_swings_with_the_period_theory_gives(tmp_path):
    assert export(pendulum(), tmp_path).ok
    model = load(tmp_path, "pendulum", "mjcf")
    model.opt.timestep = 0.0005
    model.opt.gravity[:] = (0, 0, -9.81)
    data = pose(model, hinge=3)
    crossings, last = [], data.joint("hinge").qpos[0]
    while len(crossings) < 5:
        mujoco.mj_step(model, data)
        now = data.joint("hinge").qpos[0]
        if last > 0 >= now:
            crossings.append(data.time)
        last = now
    measured = np.mean(np.diff(crossings))
    mass = ALUMINIUM * 10 * 6 * 120 * 1e-6
    about_hinge = mass * ((0.010**2 + 0.120**2) / 12 + 0.060**2)
    theory = 2 * math.pi * math.sqrt(about_hinge / (mass * 9.81 * 0.060))
    assert measured == pytest.approx(theory, rel=0.01)


@pytest.mark.parametrize("kind", ["mjcf", "urdf"])
def test_a_two_link_arm_moves_the_way_its_joints_say(tmp_path, kind):
    robot = arm()
    export(robot, tmp_path)
    model = load(tmp_path, "arm", kind)
    shoulder, elbow = robot.joints
    tip = np.array([100.0, 0, 8, 1])  # a point on the forearm, mm, at the zero pose
    want = (shoulder.transform(30) @ elbow.transform(40) @ tip)[:3] / 1000
    data = pose(model, shoulder=30, elbow=40)
    body = data.body("fore")
    local = (tip[:3] - elbow.origin) / 1000
    assert body.xpos + body.xmat.reshape(3, 3) @ local == pytest.approx(want, abs=1e-9)


def test_a_four_bar_moves_the_same_from_mjcf_and_from_urdf_with_its_loop_file(tmp_path):
    export(four_bar(), tmp_path)
    paths = {}
    for kind in ("mjcf", "urdf"):
        model = load(tmp_path, "fourbar", kind)
        model.opt.timestep = 0.001
        data = pose(model, a=30, b=-30, d=30)
        trail = []
        for step in range(400):
            mujoco.mj_step(model, data)
            if step % 50 == 0:
                trail.append([data.joint(n).qpos[0] for n in "abd"])
        paths[kind] = np.array(trail)
    assert paths["mjcf"] == pytest.approx(paths["urdf"], abs=0.02)
    assert np.ptp(paths["mjcf"][:, 0]) > 0.1  # it did move
    assert paths["mjcf"][:, 0] == pytest.approx(paths["mjcf"][:, 2], abs=0.02)  # a parallelogram stays one


def test_sdf_holds_the_loop_as_a_joint_of_its_own(tmp_path):
    export(four_bar(), tmp_path)
    model = ET.parse(tmp_path / "fourbar.sdf").getroot().find("model")
    joints = {j.get("name"): (j.findtext("parent"), j.findtext("child")) for j in model.findall("joint")}
    assert joints["c"] == ("coupler", "right") and set("abd") <= set(joints)
    c = next(j for j in model.findall("joint") if j.get("name") == "c")
    right = next(l for l in model.findall("link") if l.get("name") == "right")
    world = [float(a) + float(b) for a, b in zip(right.findtext("pose").split()[:3], c.findtext("pose").split()[:3])]
    assert world == pytest.approx((0.080, 0, 0.040))


def test_a_loop_in_urdf_is_always_warned_about(tmp_path):
    report = export(four_bar(), tmp_path)
    [warning] = [d for d in report.diagnostics if d.code == "R001"]
    assert report.ok and "loop" in warning.message and "fourbar.loops.yaml" in warning.fix
    assert "<joint name=\"c\"" not in (tmp_path / "fourbar.urdf").read_text()


def test_effort_and_velocity_nobody_gave_are_called_placeholders(tmp_path):
    assert [d.code for d in export(pendulum(), tmp_path).diagnostics] == ["R002"]


def open_part():
    part = box((10, 10, 10), (0, 0, 0))
    part.update_faces(range(len(part.faces) - 1))
    return part


def test_an_open_mesh_is_a_fail_and_writes_nothing(tmp_path):
    robot = Robot("r", [Link("base", [open_part()], ALUMINIUM)], [])
    report = export(robot, tmp_path / "out")
    assert report.verdict == Verdict.FAIL and "base" in str(report) and not (tmp_path / "out").exists()


def two(*joints, closures=()):
    return Robot("r", [link("a", (5, 5, 5), (0, 0, 0)), link("b", (5, 5, 5), (10, 0, 0))], list(joints), list(closures))


def hinge(name="j", parent="a", child="b"):
    return RotatingJoint(name, parent, child, (0, 0, 1), (0, 1))


@pytest.mark.parametrize("make,says", [
    (lambda: two(), "one root"),
    (lambda: two(hinge(child="z")), "unknown"),
    (lambda: two(hinge(), hinge("k")), "two joints"),
    (lambda: two(hinge(), hinge("k", "b", "a")), "one root"),
    (lambda: two(hinge(), closures=[Closure("j", "a", "b", (0, 0, 0), (0, 0, 1))]), "share"),
    (lambda: link("bad name", (5, 5, 5), (0, 0, 0)), "name"),
    (lambda: Link("a", [box((1, 1, 1), (0, 0, 0))], 0), "density"),
    (lambda: link("a", (1, 1, 1), (0, 0, 0), measured_mass=float("nan")), "measured_mass"),
])
def test_a_robot_that_cannot_be_written_is_refused(make, says):
    with pytest.raises(ValueError, match=says):
        make()


def test_command_line_runs_a_robot_file(tmp_path, capsys):
    f = tmp_path / "r.py"
    f.write_text("import trimesh\nfrom robotexport.model import Link, Robot\n"
                 "robot = Robot('one', [Link('base', [trimesh.creation.box((5, 5, 5))], 1.2)], [])\n")
    assert main([str(f), "-o", str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "one.urdf").exists() and "pass" in capsys.readouterr().out
    assert main([str(tmp_path / "none.py")]) == 2


def test_a_rounded_part_exports(tmp_path):
    from build123d import Box, Sphere, fillet

    robot = Robot("round", [Link("base", [Sphere(10), fillet(Box(20, 20, 10).edges(), 2)], ALUMINIUM)], [])
    assert export(robot, tmp_path).ok


def test_a_mesh_too_big_for_mujoco_is_refused(tmp_path):
    ball = trimesh.creation.icosphere(subdivisions=7, radius=10)
    report = export(Robot("big", [Link("base", [ball], ALUMINIUM)], []), tmp_path / "out")
    assert report.verdict == Verdict.FAIL and "200000" in str(report) and not (tmp_path / "out").exists()


def test_two_robots_in_one_folder_keep_their_own_meshes(tmp_path):
    for name, size in (("small", 5), ("large", 20)):
        export(Robot(name, [link("base", (size, size, size), (0, 0, 0))], []), tmp_path)
    for name, size in (("small", 5), ("large", 20)):
        mesh = mujoco.MjModel.from_xml_path(str(tmp_path / f"{name}.xml"))
        assert np.ptp(mesh.mesh_vert[:, 0]) == pytest.approx(size / 1000, rel=1e-3)
    assert (tmp_path / "small.urdf").read_text().count("meshes/small/base.stl") == 2


def test_two_robots_with_one_name_are_not_written(tmp_path, capsys):
    f = tmp_path / "r.py"
    f.write_text("import trimesh\nfrom robotexport.model import Link, Robot\n"
                 "a = Robot('one', [Link('base', [trimesh.creation.box((5, 5, 5))], 1.2)], [])\n"
                 "b = Robot('One', [Link('base', [trimesh.creation.box((9, 9, 9))], 1.2)], [])\n")
    assert main([str(f), "-o", str(tmp_path / "out")]) == 2 and not (tmp_path / "out").exists()


def named(a, b, joint):
    return Robot("r", [link(a, (5, 5, 5), (0, 0, 0)), link(b, (5, 5, 5), (10, 0, 0))], [hinge(joint, a, b)])


@pytest.mark.parametrize("make,says", [
    (lambda: named("Arm", "arm", "j"), "same name"),
    (lambda: named("a", "b", "a"), "same name"),
    (lambda: named("world", "b", "j"), "reserved"),
    (lambda: named("a", "b", "a_to_world"), "reserved"),
    (lambda: named("a", "b", "__j__"), "reserved"),
    (lambda: two(hinge(), closures=[Closure("c", "a", "a", (0, 0, 0), (0, 0, 1))]), "itself"),
    (lambda: Closure("c", "a", "b", (0, 0, 0), (0, 0, 1), (90, -90)), "limits"),
])
def test_names_and_loops_that_would_not_load_are_refused(make, says):
    with pytest.raises(ValueError, match=says):
        make()


def test_limits_on_a_loop_joint_are_written_where_they_can_be(tmp_path):
    base = four_bar()
    c = base.closures[0]
    robot = Robot("fourbar", base.links, base.joints, [Closure(c.name, c.link_a, c.link_b, c.origin, c.axis, (-45, 45))])
    report = export(robot, tmp_path)
    assert yaml.safe_load((tmp_path / "fourbar.loops.yaml").read_text())["loops"][0]["limits"] == [-45, 45]
    assert "R004" in [d.code for d in report.diagnostics]


def test_an_old_loop_file_does_not_survive_a_robot_without_loops(tmp_path):
    export(four_bar(), tmp_path)
    bar = four_bar()
    export(Robot("fourbar", bar.links, bar.joints), tmp_path)
    assert not (tmp_path / "fourbar.loops.yaml").exists()


@pytest.mark.parametrize("body", ["import sys\nsys.exit(0)\n", "raise SystemExit\n"])
def test_a_robot_file_that_exits_is_not_a_pass(tmp_path, capsys, body):
    f = tmp_path / "r.py"
    f.write_text(body)
    assert main([str(f)]) == 2 and "unknown" in capsys.readouterr().out
