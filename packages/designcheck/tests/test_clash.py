"""Clashes in motion. Angles are degrees, lengths mm."""
import math

import pytest
import trimesh

from designcheck.clash import RotatingJoint, check_clashes


def box(x, y, z):
    """A box from its (low, high) range on each axis."""
    size = [h - l for l, h in (x, y, z)]
    centre = [(h + l) / 2 for l, h in (x, y, z)]
    return trimesh.creation.box(size, trimesh.transformations.translation_matrix(centre))


def post(angle, reach, radius=0.5):
    m = trimesh.creation.cylinder(radius=radius, height=10, sections=64)
    a = math.radians(angle)
    m.apply_translation((reach * math.cos(a), reach * math.sin(a), 2))
    return m


ARM = box((10, 60), (-2, 2), (0, 4))
SHOULDER = RotatingJoint("shoulder", parent="base", child="arm", axis=(0, 0, 1), limits=(-90, 90))


def test_thin_post_that_30_degree_steps_miss_is_found():
    parts = {"base": post(45, 50), "arm": ARM}
    # The trap is real: every 30 degree sample is clear.
    for angle in range(-90, 91, 30):
        turned = ARM.copy().apply_transform(trimesh.transformations.rotation_matrix(math.radians(angle), (0, 0, 1)))
        manager = trimesh.collision.CollisionManager()
        manager.add_object("post", parts["base"])
        assert manager.min_distance_single(turned) > 1.0

    report = check_clashes(parts, [SHOULDER], gap=1.0)

    assert not report.ok
    [clash] = report.clashes
    assert {clash.a, clash.b} == {"base", "arm"}
    assert clash.joint == "shoulder"
    # centre lines 3.5 mm apart at 50 mm reach: 45 +/- asin(3.5 / 50)
    half = math.degrees(math.asin(3.5 / 50))
    assert clash.start == pytest.approx(45 - half, abs=0.3)
    assert clash.end == pytest.approx(45 + half, abs=0.3)
    assert math.dist(clash.location[:2], (35.4, 35.4)) < 5
    assert report.methods[("arm", "base")] == "conservative"


def test_arm_that_turns_freely_is_clean():
    report = check_clashes({"base": post(45, 80), "arm": ARM}, [SHOULDER], gap=1.0)
    assert report.ok
    assert report.clashes == []


def test_message_names_parts_joint_and_angles():
    report = check_clashes({"base": post(45, 50), "arm": ARM}, [SHOULDER], gap=1.0)
    assert "arm" in str(report) and "base" in str(report)
    assert "41.0° to 49.0° of shoulder" in str(report)


def test_joint_naming_an_unknown_part_is_rejected():
    with pytest.raises(ValueError, match="unknown part"):
        check_clashes({"arm": ARM}, [SHOULDER])
