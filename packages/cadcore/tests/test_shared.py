import math

import numpy as np
import pytest

from cadcore import units
from cadcore.joint import RotatingJoint
from cadcore.profiles import Printer, available, load_printer


def test_joint_turns_about_its_axis_and_origin():
    joint = RotatingJoint("j", "a", "b", (0, 0, 2), (-90, 90), origin=(10, 0, 0))
    assert joint.transform(90) @ [20, 0, 0, 1] == pytest.approx([10, 10, 0, 1])
    points = np.array([[13, 4, 0], [10, 0, 12]])
    assert joint.reach(points) == pytest.approx(5) and joint.extent(points) == pytest.approx(12)


@pytest.mark.parametrize("change", [
    dict(limits=(1, -1)), dict(limits=(0, math.nan)), dict(axis=(0, 0, 0)), dict(origin=(math.inf, 0, 0)),
    dict(play=-0.1, bearing_spacing=5), dict(play=0.1)])
def test_impossible_joints_are_refused(change):
    with pytest.raises(ValueError):
        RotatingJoint(**{**dict(name="j", parent="a", child="b", axis=(0, 0, 1), limits=(0, 1)), **change})


def test_units_are_in_mm_g_s():
    assert units.UNITS["m"] == (1000, (1, 0, 0)) and units.UNITS["kg"] == (1000, (0, 1, 0))
    assert units.NAMES[(1, 0, 0)] == "length"


def test_printers_are_defined_once_and_answer_to_short_names():
    assert available("printers") == ["bambu_p1p", "prusa_mk3"]
    assert load_printer("p1p") == load_printer("bambu_p1p")
    assert load_printer("mk3").build_volume == (250, 210, 210)


def test_impossible_printers_are_refused():
    with pytest.raises(ValueError):
        Printer("x", (200, float("nan"), 200))


def test_there_is_only_one_definition_of_each_shared_thing():
    import designcheck.clash
    import printcheck

    assert designcheck.clash.RotatingJoint is RotatingJoint
    assert printcheck.load_printer is load_printer
    from fits.coupon import printers

    for short in ("p1p", "mk3"):
        assert printers()[short]["volume"] == list(load_printer(short).build_volume)
