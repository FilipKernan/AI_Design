import math

import numpy as np
import pytest
from cadcore.report import Verdict
from mechanisms import parallel_lift, short_rocker
from scipy.integrate import solve_bvp

from looplink.flexure import Strip, check_flexures


def strip(**changes):
    return Strip(**{"thickness": 0.8, "length": 20, "width": 8, "along": (1, 0, 0), **changes})


@pytest.mark.parametrize("bend,thickness,length", [(15, 0.4, 5.2), (30, 0.4, 10.5), (45, 0.8, 31.4), (90, 0.8, 62.8)])
def test_the_lengths_in_the_spec_keep_strain_at_one_percent(bend, thickness, length):
    assert strip(thickness=thickness).length_for(bend) == pytest.approx(length, abs=0.06)
    assert strip(thickness=thickness, length=length).strain(bend) == pytest.approx(0.01, rel=0.01)


def test_a_moment_bends_it_into_a_circular_arc():
    s, turn = strip(), math.radians(45)
    bent = s.bend(moment=s.stiffness * turn)
    assert bent.angle == pytest.approx(45, abs=0.01)
    assert bent.tip == pytest.approx((20 * math.sin(turn) / turn, 20 * (1 - math.cos(turn)) / turn), abs=0.03)
    assert bent.peak_strain == pytest.approx(s.strain(45), rel=1e-3)
    assert s.torque(45) == pytest.approx(s.stiffness * turn)


def exact_end_force(s, force):
    """The tip of a strip under a force that keeps its direction, solved as a boundary value problem."""
    ei = s.stiffness * s.length

    def slopes(_, y):  # angle, curvature, x, y
        return np.array([y[1], -force * np.cos(y[0]) / ei, np.cos(y[0]), np.sin(y[0])])

    ends = lambda a, b: np.array([a[0], b[1], a[2], a[3]])
    at = np.linspace(0, s.length, 50)
    found = solve_bvp(slopes, ends, at, np.zeros((4, at.size)), tol=1e-8)
    assert found.success, found.message
    return found.sol(s.length)


def test_a_large_push_matches_the_exact_bending_solution():
    s = strip()
    force = 2.2 * s.stiffness / s.length  # about 52 degrees
    angle, _, x, y = exact_end_force(s, force)
    bent = s.bend(fy=force)
    assert 45 < math.degrees(angle) < 60
    assert bent.tip == pytest.approx((x, y), abs=0.03)
    assert bent.angle == pytest.approx(math.degrees(angle), abs=0.2)


def test_a_push_at_the_end_doubles_the_peak_strain():
    s = strip()
    pushed = s.push(5)
    assert pushed.angle == pytest.approx(5, abs=0.01)
    assert pushed.peak_strain == pytest.approx(2 * s.strain(5), rel=0.01)
    assert s.push(-5).angle == pytest.approx(-5, abs=0.01)
    assert s.push(90).angle == pytest.approx(90, abs=0.01)


@pytest.mark.parametrize("changes", [{"thickness": 0}, {"length": -1}, {"width": float("nan")}, {"modulus": 0},
                                     {"strain_limit": 0}, {"along": (0, 0, 0)}, {"length": 1}])
def test_a_strip_that_makes_no_sense_is_refused(changes):
    with pytest.raises(ValueError, match="strip"):
        strip(**changes)


def codes(report):
    return [d.code for d in report.diagnostics]


def test_a_long_enough_strip_passes():
    report = check_flexures(parallel_lift(), {"a": (-20, 20)}, {"a": strip(length=40)})
    assert report.verdict == Verdict.PASS and codes(report) == []


def test_too_much_strain_fails_and_says_how_long_to_make_it():
    report = check_flexures(parallel_lift(), {"a": (-45, 45)}, {"b": strip()})
    assert report.verdict == Verdict.FAIL and codes(report) == ["F001"]
    assert "at least 31.4 mm" in report.diagnostics[0].fix


def test_strain_that_passes_only_when_bent_evenly_is_a_warning():
    report = check_flexures(parallel_lift(), {"a": (-30, 30)}, {"a": strip(length=30)})
    assert report.verdict == Verdict.PASS and codes(report) == ["F002"]


def test_a_strip_that_would_bend_across_its_layers_fails():
    report = check_flexures(parallel_lift(), {"a": (-20, 20)}, {"a": strip(length=40, along=(1, 0, 1))})
    assert codes(report) == ["F003"]


def test_a_strip_that_never_returns_to_straight_is_held_bent():
    report = check_flexures(parallel_lift(), {"a": (10, 20)}, {"a": strip(length=40)})
    assert codes(report) == ["F004"]


def test_a_flexing_closure_is_checked_too():
    report = check_flexures(parallel_lift(), {"a": (-45, 45)}, {"c": strip()})
    assert codes(report) == ["F001"]


def test_a_position_that_cannot_be_reached_leaves_it_undecided():
    report = check_flexures(short_rocker(), {"a": (-120, 0)}, {"a": strip(length=100)})
    assert report.verdict == Verdict.UNKNOWN and "F005" in codes(report)


def test_a_strip_must_name_a_joint_that_exists():
    with pytest.raises(ValueError, match="no joint or closure called 'z'"):
        check_flexures(parallel_lift(), {"a": (-20, 20)}, {"z": strip()})
    with pytest.raises(ValueError, match="at least one strip"):
        check_flexures(parallel_lift(), {"a": (-20, 20)}, {})


def test_a_range_through_a_lock_up_is_left_undecided():
    report = check_flexures(parallel_lift(), {"a": (-100, 100)}, {"a": strip(thickness=0.4, length=200)})
    assert report.verdict == Verdict.UNKNOWN and "F006" in codes(report)


def test_one_strip_that_cannot_be_solved_hides_no_other_failure():
    strips = {"a": strip(thickness=0.4, length=80), "b": strip(length=10)}
    report = check_flexures(parallel_lift(), {"a": (0, 180)}, strips)
    assert {(d.code, d.source) for d in report.diagnostics} >= {("F001", "b"), ("F007", "a")}
    assert "C001" not in codes(report) and report.verdict == Verdict.FAIL
