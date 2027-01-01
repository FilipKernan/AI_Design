import math

import numpy as np
import pytest
from cadcore.joint import Closure
from cadcore.report import Verdict
from mechanisms import Y, double_lift, five_bar, hinge, parallel_lift, short_rocker

from linkage.mechanism import Linkage, NoSolution


@pytest.mark.parametrize("make", [parallel_lift, double_lift])
@pytest.mark.parametrize("angle", [-70, -20, 35, 70])
def test_a_parallel_lift_keeps_its_coupler_level(make, angle):
    mechanism = make()
    pose = mechanism.solve({"a": angle})
    assert pose.angles["b"] == pytest.approx(-angle, abs=1e-4)
    assert pose.angles["d"] == pytest.approx(angle, abs=1e-4)
    assert pose.gap < 0.001
    assert mechanism.transform("coupler", pose)[:3, :3] == pytest.approx(np.eye(3), abs=1e-6)


def test_two_motors_place_the_tip_of_a_five_bar():
    mechanism = five_bar()
    pose = mechanism.solve({"ml": -15, "mr": 15})
    left = (mechanism.transform("l2", pose) @ [30, 0, 90, 1])[:3]
    right = (mechanism.transform("r2", pose) @ [30, 0, 90, 1])[:3]
    assert math.dist(left, right) < 0.001
    assert left[0] == pytest.approx(30, abs=1e-3)  # a symmetrical move keeps the tip central


def test_a_position_it_cannot_reach_is_an_error_not_a_nearest_guess():
    with pytest.raises(NoSolution, match="can't close"):
        short_rocker().solve({"a": -120})


def test_a_good_range_passes():
    report = parallel_lift().check({"a": (-45, 45)})
    assert report.verdict == Verdict.PASS and report.diagnostics == []
    assert [c.method for c in report.checks] == ["sampled"] * len(report.checks)


def test_a_range_it_cannot_close_over_fails_and_says_where():
    report = short_rocker().check({"a": (-120, 0)})
    [found] = [d for d in report.diagnostics if d.code == "L001"]
    assert report.verdict == Verdict.FAIL and "a = " in found.message and found.fix


def test_a_position_near_lock_up_is_warned_about():
    report = parallel_lift().check({"a": (0, 88)})  # at 90 the cranks lie flat and it can fold either way
    [found] = [d for d in report.diagnostics if d.code == "L002"]
    assert report.ok and "lock" in found.message and found.fix


def test_a_part_left_free_to_move_is_reported():
    lift = parallel_lift()
    loose = Linkage("loose", [*lift.links, "flap"], [*lift.joints, hinge("f", "coupler", "flap", 40, 40)],
                    lift.closures, drivers=["a"])
    report = loose.check({"a": (-10, 10)})
    assert report.verdict == Verdict.FAIL and "L003" in [d.code for d in report.diagnostics] and "f" in str(report)


@pytest.mark.parametrize("make,says", [
    (lambda: Linkage("x", parallel_lift().links, parallel_lift().joints, parallel_lift().closures, drivers=["zz"]), "zz"),
    (lambda: Linkage("x", parallel_lift().links, parallel_lift().joints,
                     [Closure("c", "coupler", "right", (81, 0, 45), (1, 0, 0))], drivers=["a"]), "drawn"),
])
def test_a_mechanism_that_makes_no_sense_is_refused(make, says):
    with pytest.raises(ValueError, match=says):
        make()


def test_a_driven_joint_must_be_given_inside_its_limits():
    with pytest.raises(ValueError, match="limits"):
        parallel_lift().solve({"a": 200})
    with pytest.raises(ValueError, match="ml"):
        five_bar().solve({"mr": 5})


def test_mujoco_agrees_through_the_range(tmp_path):
    """Drive the exported four-bar in MuJoCo and compare with the solver."""
    import mujoco
    import trimesh
    from robotexport.export import export
    from robotexport.model import Link, Robot

    mechanism = parallel_lift()
    boxes = {"ground": ((100, 5, 8), (40, 10, -8)), "left": ((6, 5, 40), (0, 0, 20)),
             "coupler": ((80, 5, 6), (40, -6, 40)), "right": ((6, 5, 40), (80, 0, 20))}
    links = [Link(n, [trimesh.creation.box(size, trimesh.transformations.translation_matrix(at))], 1.24)
             for n, (size, at) in boxes.items()]
    export(Robot("lift", links, mechanism.joints, mechanism.closures), tmp_path)
    model = mujoco.MjModel.from_xml_path(str(tmp_path / "lift.xml"))
    model.opt.gravity[:] = 0
    data = mujoco.MjData(model)
    servo = model.joint("a")
    for step in range(3000):
        target = math.radians(50) * min(1, step / 2000)
        data.qfrc_applied[servo.dofadr[0]] = 2 * (target - data.qpos[servo.qposadr[0]]) - 0.05 * data.qvel[servo.dofadr[0]]
        mujoco.mj_step(model, data)
    want = mechanism.solve({"a": math.degrees(data.qpos[servo.qposadr[0]])})
    for name in "bd":
        assert math.degrees(data.joint(name).qpos[0]) == pytest.approx(want.angles[name], abs=0.5)
