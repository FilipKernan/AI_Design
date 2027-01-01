"""Clashes in motion. Angles are degrees, lengths mm."""
import math

import numpy as np
import pytest
import trimesh

from designcheck.clash import _Fixed, RotatingJoint, check_clashes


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


def test_part_swallowed_by_another_counts_as_overlapping():
    parts = {"base": box((-40, 40), (20, 60), (-20, 20)), "bead": box((-1, 1), (38, 42), (-1, 1)),
             "arm": ARM}
    report = check_clashes(parts, [SHOULDER], touching=[("arm", "base")])
    found = [c for c in report.clashes if {c.a, c.b} == {"base", "bead"}]
    assert len(found) == 1 and found[0].gap == 0


def test_every_pair_is_checked_including_parts_with_no_joint():
    parts = {"base": post(45, 50), "arm": ARM, "cover": post(-45, 50)}
    report = check_clashes(parts, [SHOULDER])
    assert {frozenset((c.a, c.b)) for c in report.clashes} == {
        frozenset(("arm", "base")), frozenset(("arm", "cover"))}
    assert report.methods[("base", "cover")] == "static"


def test_fixed_parts_too_close_are_reported_without_angles():
    parts = {"base": box((0, 10), (0, 10), (0, 10)), "cover": box((10.5, 20), (0, 10), (0, 10))}
    [clash] = check_clashes(parts, []).clashes
    assert clash.joint is None and clash.gap == pytest.approx(0.5)
    assert "0.50 mm apart" in str(clash)


@pytest.mark.parametrize("mark", ["touching", "sliding"])
def test_pairs_marked_as_in_contact_are_not_held_to_the_gap(mark):
    parts = {"base": post(45, 61.8), "arm": ARM}  # the tip passes 1.3 mm from the post
    assert not check_clashes(parts, [SHOULDER], gap=2.0).ok
    report = check_clashes(parts, [SHOULDER], gap=2.0, **{mark: [("base", "arm")]})
    assert report.ok
    assert report.methods[("arm", "base")] == f"{mark}, sampled"


def test_print_error_is_added_to_the_gap():
    parts = {"base": post(45, 61.8), "arm": ARM}  # the tip passes 1.3 mm from the post
    assert check_clashes(parts, [SHOULDER], gap=1.0).ok
    assert not check_clashes(parts, [SHOULDER], gap=1.0, print_error=0.5).ok


def test_joint_play_adds_tip_wobble_to_the_gap():
    parts = {"base": post(45, 61.8), "arm": ARM}
    loose = RotatingJoint("shoulder", "base", "arm", (0, 0, 1), (-90, 90), play=0.2, bearing_spacing=20)
    # 0.2 mm of play x 60 mm reach / 20 mm between bearings = 0.6 mm of wobble
    assert not check_clashes(parts, [loose], gap=1.0).ok


ELBOW = RotatingJoint("elbow", parent="arm", child="forearm", axis=(0, 0, 1), origin=(60, 0, 0),
                      limits=(-180, 180))


def test_two_joints_between_parts_are_sampled_and_say_so():
    parts = {"base": box((-5, 5), (-5, 5), (0, 8)), "arm": ARM.copy(),
             "forearm": box((62, 120), (-2, 2), (4, 8))}
    report = check_clashes(parts, [SHOULDER, ELBOW], touching=[("base", "arm"), ("arm", "forearm")])
    assert report.methods[("base", "forearm")] == "sampled"
    [clash] = report.clashes  # the forearm folds back onto the base
    assert set(clash.pose) == {"shoulder", "elbow"}
    assert "sampled" in str(clash)


def test_part_with_two_parents_is_rejected():
    second = RotatingJoint("extra", "cover", "arm", (0, 0, 1), (0, 10))
    with pytest.raises(ValueError, match="closed loop"):
        check_clashes({"base": ARM, "arm": ARM, "cover": ARM}, [SHOULDER, second])


def test_mesh_with_holes_is_rejected():
    open_box = box((0, 10), (0, 10), (0, 10))
    open_box.update_faces(range(len(open_box.faces) - 2))
    with pytest.raises(ValueError, match="watertight"):
        check_clashes({"base": open_box, "arm": ARM}, [SHOULDER])


def test_build123d_solids_are_accepted():
    build123d = pytest.importorskip("build123d")
    parts = {"base": build123d.Pos(15, 0, 0) * build123d.Box(5, 5, 5), "arm": build123d.Box(10, 4, 4)}
    assert not check_clashes(parts, [], gap=8.0).ok  # they are 7.5 mm apart
    assert check_clashes(parts, [], gap=7.0).ok


def _design(post_reach):
    from designcheck import Design, mm

    d = Design("lift")
    d.param("reach", post_reach * mm, min=40 * mm, max=100 * mm, step=1 * mm)
    d.moves("lift", lambda p: ({"base": post(45, p.reach), "arm": ARM}, [SHOULDER]), gap=1.0)
    return d


def test_design_reports_a_clash_as_a_diagnostic():
    result = _design(50).check()
    assert not result.ok
    [found] = result.diagnostics
    assert found.code == "D060"
    assert "arm hits base from" in found.message or "base hits arm from" in found.message
    assert found.data["joint"] == "shoulder"
    assert '"D060"' in result.to_json()


def test_design_without_clashes_passes_and_fast_mode_skips_geometry():
    assert _design(80).check().ok
    fast = _design(50).check(geometry=False)
    assert fast.ok and fast.diagnostics == []


def test_clash_code_can_be_explained():
    from designcheck.design import EXPLAIN

    assert "clash" in EXPLAIN["D060"].lower() or "hit" in EXPLAIN["D060"].lower()


# An arm resting on a pivot block: they touch by design, and a post on that block is in the arm's way.
PIVOT = box((-8, 8), (-8, 8), (-4, 0))


def test_touching_pair_is_still_checked_for_overlap():
    base = trimesh.boolean.union([PIVOT, box((20, 45), (-10, -4), (-4, 0)), post(-10, 40, radius=2)])
    report = check_clashes({"base": base, "arm": ARM.copy().apply_translation((-12, 0, 0))}, [SHOULDER],
                           touching=[("arm", "base")])
    [clash] = report.clashes
    assert clash.joint == "shoulder" and clash.start < -10 < clash.end
    assert report.methods[("arm", "base")] == "touching, sampled"


def test_touching_pair_that_only_touches_is_clean():
    report = check_clashes({"base": PIVOT, "arm": ARM.copy().apply_translation((-12, 0, 0))}, [SHOULDER],
                           touching=[("arm", "base")])
    assert report.ok


def test_joint_play_tilts_tall_parts_too():
    mast = trimesh.creation.cylinder(radius=2, height=200, sections=64).apply_translation((0, 0, 100))
    shelf = box((3.5, 20), (-5, 5), (190, 200))  # 1.5 mm from the mast
    yaw = RotatingJoint("yaw", "base", "mast", (0, 0, 1), (-90, 90), play=0.5, bearing_spacing=20)
    parts = {"base": box((-5, 5), (-5, 5), (-5, -2)), "mast": mast, "shelf": shelf}
    report = check_clashes(parts, [yaw], gap=1.0)
    assert any({c.a, c.b} == {"mast", "shelf"} for c in report.clashes)


def test_wobble_of_a_chain_uses_its_stretched_out_reach():
    # Folded back at 0 degrees the forearm's tip is near the shoulder; stretched out it is 122 mm away.
    shoulder = RotatingJoint("shoulder", "base", "arm", (0, 0, 1), (0, 0), play=0.5, bearing_spacing=20)
    elbow = RotatingJoint("elbow", "arm", "forearm", (0, 0, 1), (0, 0), origin=(60, 0, 0))
    parts = {"base": box((-5, 5), (-5, 5), (0, 4)), "arm": ARM,
             "forearm": box((0, 58), (10, 14), (0, 4))}
    report = check_clashes(parts, [shoulder, elbow], gap=2.0, touching=[("base", "arm"), ("arm", "forearm")])
    # the parts are 5 mm apart: 2 mm gap + 0.5 x 122 / 20 = 3.05 mm of wobble
    assert not report.ok


def test_reversed_limits_are_rejected():
    with pytest.raises(ValueError, match="limits"):
        RotatingJoint("shoulder", "base", "arm", (0, 0, 1), (90, -90))


def test_two_joints_with_one_name_are_rejected():
    second = RotatingJoint("shoulder", "arm", "forearm", (0, 0, 1), (0, 10))
    with pytest.raises(ValueError, match="name"):
        check_clashes({"base": ARM, "arm": ARM, "forearm": ARM}, [SHOULDER, second])


CLEAR_CHAIN = {"base": box((-5, 5), (-5, 5), (-20, -10)), "arm": ARM,
               "forearm": box((62, 120), (-2, 2), (4, 8))}


def test_a_clean_sampled_check_says_it_was_sampled():
    report = check_clashes(CLEAR_CHAIN, [SHOULDER, ELBOW], touching=[("arm", "forearm")])
    assert report.ok and "sampled" in str(report)


def test_a_design_warns_when_a_pass_rests_on_samples():
    from designcheck import Design

    d = Design("chain")
    d.moves("reach", lambda p: (CLEAR_CHAIN, [SHOULDER, ELBOW]), touching=[("arm", "forearm")])
    result = d.check()
    assert result.ok
    [note] = result.diagnostics
    assert note.code == "D061" and note.level == "warning"


def shaft_in_bore(radius, shaft_extra=0.0):
    """A shaft standing in a ring whose bore has the same radius, turning."""
    ring = trimesh.creation.annulus(r_min=radius, r_max=radius + 4, height=8, sections=64)
    shaft = trimesh.creation.cylinder(radius=radius + shaft_extra, height=8, sections=64)
    spin = RotatingJoint("spin", "ring", "shaft", (0, 0, 1), (0, 360))
    return {"ring": ring, "shaft": shaft}, [spin]


@pytest.mark.parametrize("mark", ["sliding", "touching"])
@pytest.mark.parametrize("radius", [5, 8, 22])
def test_a_shaft_in_a_bore_of_the_same_size_is_not_an_overlap(radius, mark):
    parts, joints = shaft_in_bore(radius)
    report = check_clashes(parts, joints, **{mark: [("ring", "shaft")]})
    assert report.ok, str(report)


@pytest.mark.parametrize("radius", [5, 8, 22])
def test_a_shaft_too_big_for_its_bore_is_still_found(radius):
    parts, joints = shaft_in_bore(radius, shaft_extra=0.2)
    assert not check_clashes(parts, joints, sliding=[("ring", "shaft")]).ok


@pytest.mark.parametrize("name,value", [("gap", float("nan")), ("gap", -1), ("print_error", float("inf"))])
def test_impossible_margins_are_refused(name, value):
    with pytest.raises(ValueError, match=name):
        check_clashes({"base": post(45, 50), "arm": ARM}, [SHOULDER], **{name: value})


def test_negative_play_is_refused():
    with pytest.raises(ValueError, match="play"):
        RotatingJoint("j", "a", "b", (0, 0, 1), (0, 1), play=-0.1, bearing_spacing=5)


def test_an_inside_out_part_is_named():
    flipped = box((0, 10), (0, 10), (0, 10))
    flipped.invert()
    with pytest.raises(ValueError, match="'base'.*inside out"):
        check_clashes({"base": flipped, "arm": ARM}, [SHOULDER], touching=[("arm", "base")])


@pytest.mark.parametrize("other", [box((0, 10), (0, 10), (0, 10)), box((0, 10), (0, 10), (9.8, 20))])
def test_real_overlaps_between_touching_parts_are_still_found(other):
    parts = {"base": box((0, 10), (0, 10), (0, 10)), "other": other}
    assert not check_clashes(parts, [], touching=[("base", "other")]).ok


def test_overlapping_faces_that_upset_the_distance_library_read_as_zero():
    """FCL aborts the whole process if asked for the distance between these two overlapping boxes."""
    base = box((-5, 5), (-5, 5), (0, 8))
    forearm = box((62, 120), (-2, 2), (4, 8))
    turn = np.array([[-2.33486982e-16, 1, 0, 2.06705571e-14],
                     [-1, -2.33486982e-16, 0, 120],
                     [0, 0, 1, 0],
                     [0, 0, 0, 1]])
    distance, _ = _Fixed(base).gap(forearm, turn)
    assert distance == 0


def test_a_rounded_part_can_be_checked_for_clashes():
    from build123d import Box, Pos, Sphere, fillet

    parts = {"ball": Sphere(10), "block": Pos(40, 0, 0) * fillet(Box(20, 20, 10).edges(), 2)}
    assert check_clashes(parts, []).ok
