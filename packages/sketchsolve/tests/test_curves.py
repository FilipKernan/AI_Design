"""Arcs, circles, tangents and holes."""
import math

import pytest

from sketchsolve import Sketch


def motor_plate():
    """A plate with rounded corners, a centre bore and a slot below it. Guesses are rough."""
    s = Sketch()
    s.point("c0", 0, 0, fixed=True)  # corner centres
    s.point("c1", 38, 1)
    s.point("c2", 41, 39)
    s.point("c3", 1, 42)
    corners = [(0, -6), (38, -5), (46, 0), (47, 39), (40, 47), (0, 46), (-7, 41), (-6, 1)]
    for i, (x, y) in enumerate(corners):
        s.point(f"p{i}", x, y)
    s.line("bottom", "p0", "p1")
    s.arc("br", "c1", "p1", "p2")
    s.line("right", "p2", "p3")
    s.arc("tr", "c2", "p3", "p4")
    s.line("top", "p4", "p5")
    s.arc("tl", "c3", "p5", "p6")
    s.line("left", "p6", "p7")
    s.arc("bl", "c0", "p7", "p0")
    s.horizontal("bottom")
    s.horizontal("top")
    s.vertical("right")
    s.vertical("left")
    for line, arcs in (("bottom", ("bl", "br")), ("right", ("br", "tr")), ("top", ("tr", "tl")), ("left", ("tl", "bl"))):
        for arc in arcs:
            s.tangent(line, arc)
    s.radius("br", "corner")
    for other in ("tr", "tl", "bl"):
        s.equal("br", other)
    s.offset("c0", "c1", dx="span", dy=0)
    s.offset("c0", "c3", dx=0, dy="rise")
    s.offset("c1", "c2", dx=0, dy="rise")

    s.point("m", 20, 20)
    s.symmetric("c0", "c2", "m")
    s.circle("bore", "m", 9)
    s.radius("bore", "bore_r")

    s.point("s0", 12, 6)
    s.point("s1", 28, 7)
    for name, x, y in (("q0", 12, 3), ("q1", 28, 3), ("q2", 28, 9), ("q3", 12, 9)):
        s.point(name, x, y)
    s.line("under", "q0", "q1")
    s.arc("east", "s1", "q1", "q2")
    s.line("over", "q2", "q3")
    s.arc("west", "s0", "q3", "q0")
    for line in ("under", "over"):
        s.horizontal(line)
        s.tangent(line, "east")
        s.tangent(line, "west")
    s.radius("east", 3)
    s.equal("east", "west")
    s.offset("c0", "s0", dx=8, dy=2)  # low enough to stay clear of the bore
    s.offset("s0", "s1", dx=16, dy=0)
    s.profile(["bottom", "br", "right", "tr", "top", "tl", "left", "bl"],
              holes=["bore", ["under", "east", "over", "west"]])
    return s


def plate_area(span, rise, corner, bore_r):
    outline = (span + 2 * corner) * (rise + 2 * corner) - (4 - math.pi) * corner**2
    return outline - math.pi * bore_r**2 - (16 * 6 + math.pi * 9)


@pytest.mark.parametrize("span,rise,corner,bore_r", [
    (40, 40, 6, 11), (30, 36, 4, 6), (80, 60, 10, 11), (31, 40, 6, 8), (120, 100, 20, 30)])
def test_motor_plate_rebuilds_across_its_size_range(span, rise, corner, bore_r):
    plate = motor_plate()
    plate.solve(span=40, rise=40, corner=6, bore_r=11)  # the nominal size, which the rough sketch is close to
    result = plate.solve(span=span, rise=rise, corner=corner, bore_r=bore_r)
    assert result.ok, str(result)
    assert result.radii["bl"] == pytest.approx(corner)
    face = result.face()
    assert face.is_valid
    assert face.area == pytest.approx(plate_area(span, rise, corner, bore_r), rel=1e-6)


def test_missing_radius_is_reported_as_loose():
    s = Sketch()
    s.point("o", 0, 0, fixed=True)
    s.circle("hole", "o", 5)
    result = s.solve()
    assert result.dof == 1 and result.loose == ["hole"]


def test_line_relations():
    s = Sketch()
    s.point("a", 0, 0, fixed=True)
    s.point("b", 10, 1)
    s.point("c", 11, 9)
    s.point("d", 1, 8)
    for name, p, q in (("ab", "a", "b"), ("bc", "b", "c"), ("cd", "c", "d"), ("da", "d", "a")):
        s.line(name, p, q)
    s.horizontal("ab")
    s.perpendicular("ab", "bc")
    s.parallel("ab", "cd")
    s.angle("ab", "da", -90)  # da runs downwards
    s.distance("a", "b", 12)
    s.equal("ab", "bc")
    result = s.solve()
    assert result.ok, str(result)
    assert result.points["c"] == pytest.approx((12, 12), abs=1e-6)
    assert result.points["d"] == pytest.approx((0, 12), abs=1e-6)


def test_points_on_curves_and_distance_to_a_line():
    s = Sketch()
    s.point("a", 0, 0, fixed=True)
    s.point("b", 20, 0, fixed=True)
    s.line("base", "a", "b")
    s.point("p", 4, 6)
    s.line_distance("p", "base", 5)
    s.point("o", 10, 0, fixed=True)
    s.circle("ring", "o", 12)
    s.radius("ring", 13)
    s.point_on("p", "ring")
    result = s.solve()
    assert result.ok, str(result)
    assert result.points["p"] == pytest.approx((-2, 5))
    s.point("q", 3, 1)
    s.point_on("q", "base")
    s.distance("a", "q", 7)
    assert s.solve().points["q"] == pytest.approx((7, 0))


NOMINAL = dict(span=40, rise=40, corner=6, bore_r=11)


def test_a_run_of_size_changes_never_flips_the_sketch():
    plate = motor_plate()
    for span, rise, corner, bore_r in [(40, 40, 6, 11), (150, 140, 30, 40), (30, 36, 4, 6), (150, 36, 4, 6),
                                       (30, 140, 12, 10), (40, 40, 6, 11)]:
        result = plate.solve(span=span, rise=rise, corner=corner, bore_r=bore_r)
        assert result.ok, f"{span} x {rise}: {result}"
        assert result.face().area == pytest.approx(plate_area(span, rise, corner, bore_r), rel=1e-6)


def test_a_failed_solve_does_not_spoil_the_next_one():
    plate = motor_plate()
    assert plate.solve(**NOMINAL).ok
    assert not plate.solve(**{**NOMINAL, "bore_r": 25}).ok
    assert plate.solve(**NOMINAL).ok


@pytest.mark.parametrize("bore_r", [18, 30])  # runs into the slot; breaks out of the outline
def test_holes_that_overlap_or_leave_the_outline_are_refused(bore_r):
    result = motor_plate().solve(**{**NOMINAL, "bore_r": bore_r})
    assert not result.ok
    assert "outline or a hole crosses" in str(result)
    with pytest.raises(ValueError, match="crosses"):
        result.face()


def test_a_mirrored_answer_is_reported_as_flipped():
    s = Sketch()
    s.point("a", 0, 0, fixed=True)
    s.point("b", 10, 0)
    s.point("c", 5, 8)
    for name, p, q in (("ab", "a", "b"), ("bc", "b", "c"), ("ca", "c", "a")):
        s.line(name, p, q)
    s.offset("a", "b", dx="w", dy=0)
    s.offset("a", "c", dx=5, dy=8)
    s.profile(["ab", "bc", "ca"])
    assert s.solve(w=10).ok
    result = s.solve(w=-10)  # c is now on the other side of the walk round the outline
    assert not result.ok and "flipped" in str(result)
