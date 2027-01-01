import math

import numpy as np
import pytest
from cadcore.joint import Closure
from cadcore.report import Verdict
from mechanisms import Y, double_lift, five_bar, hinge, parallel_lift, short_rocker

from looplink.mechanism import Linkage, NoSolution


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
                     [Closure("c", "coupler", "nowhere", (80, 0, 40), Y)], drivers=["a"]), "nowhere"),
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
        # Gains small enough for parts that weigh grams.
        error = target - data.qpos[servo.qposadr[0]]
        data.qfrc_applied[servo.dofadr[0]] = 0.01 * error - 0.0005 * data.qvel[servo.dofadr[0]]
        mujoco.mj_step(model, data)
    # A simulation that blew up is reset to the start, which would agree with the solver and prove nothing.
    assert not any(w.number for w in data.warning), "the simulation was unstable"
    assert math.degrees(data.qpos[servo.qposadr[0]]) == pytest.approx(50, abs=5)
    want = mechanism.solve({"a": math.degrees(data.qpos[servo.qposadr[0]])})
    for name in "bd":
        assert math.degrees(data.joint(name).qpos[0]) == pytest.approx(want.angles[name], abs=0.5)


def test_it_stays_in_the_drawn_arrangement_past_a_lock_up_and_says_it_passed_one():
    mechanism = parallel_lift()
    for angle in (100, 120):
        pose = mechanism.solve({"a": angle})
        assert pose.angles["b"] == pytest.approx(-angle, abs=1e-3)
        assert pose.angles["d"] == pytest.approx(angle, abs=1e-3)
        assert pose.past_lock_up
    assert not mechanism.solve({"a": 60}).past_lock_up


@pytest.mark.parametrize("top", [120, 101])
def test_a_range_through_a_lock_up_is_not_a_pass(top):
    report = parallel_lift().check({"a": (0, top)})
    [found] = [d for d in report.diagnostics if d.code == "L004"]
    assert report.verdict == Verdict.UNKNOWN and "either" in found.message and found.fix


def limited(joint_limits=(-180, 180), closure_limits=(-180, 180)):
    lift = parallel_lift()
    a, b, _ = lift.joints
    return Linkage("limited", lift.links, [a, b, hinge("d", "ground", "right", 80, 0, joint_limits)],
                   [Closure("c", "coupler", "right", (80, 0, 40), Y, closure_limits)], drivers=["a"])


@pytest.mark.parametrize("mechanism,who", [(limited(joint_limits=(-5, 5)), "d"),
                                           (limited(closure_limits=(-1, 1)), "c")])
def test_the_limits_of_undriven_joints_and_closures_count(mechanism, who):
    with pytest.raises(NoSolution, match=f"{who} .*limits"):
        mechanism.solve({"a": 45})
    report = mechanism.check({"a": (-45, 45)})
    [found] = [d for d in report.diagnostics if d.code == "L005"]
    assert report.verdict == Verdict.FAIL and f"{who} " in found.message


def broken(**change):
    lift = parallel_lift()
    given = {"links": lift.links, "joints": lift.joints, "closures": lift.closures, "drivers": ["a"], **change}
    return Linkage("x", **given)


@pytest.mark.parametrize("change,says", [
    ({"closures": []}, "no loop"),
    ({"links": ["ground", "left", "coupler", "right", "left"]}, "twice"),
    ({"drivers": ["a", "a"]}, "twice"),
    ({"closures": [Closure("a", "coupler", "right", (80, 0, 40), Y)]}, "twice"),
    ({"links": ["ground", "left", "coupler", "right", "spare"]}, "one root"),
])
def test_other_mechanisms_that_make_no_sense_are_refused(change, says):
    with pytest.raises(ValueError, match=says):
        broken(**change)


@pytest.mark.parametrize("step", [0.25, 0.5, 1.0, 1.7, 2.0])
def test_chaining_short_solves_through_a_lock_up_keeps_the_arrangement(step):
    lift = parallel_lift()
    pose = lift.solve({"a": 0})
    for i in range(1, round(130 / step) + 1):
        pose = lift.solve({"a": min(i * step, 130)}, start=pose)
    assert pose.angles["b"] == pytest.approx(-pose.angles["a"], abs=0.1)
    assert pose.past_lock_up


def test_turning_back_after_a_lock_up_keeps_the_arrangement():
    lift = parallel_lift()
    there = lift.solve({"a": 120})
    back = lift.solve({"a": 119.5}, start=there)
    home = lift.solve({"a": 30}, start=back)
    assert home.angles["b"] == pytest.approx(-30, abs=0.1)
