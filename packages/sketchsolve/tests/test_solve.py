"""Lengths are mm."""
import pytest

from sketchsolve import Sketch


def rectangle(with_height=True):
    """A rough four-sided sketch, deliberately not yet square."""
    s = Sketch()
    s.point("a", 0, 0, fixed=True)
    s.point("b", 37, 2)
    s.point("c", 39, 18)
    s.point("d", -1, 21)
    for name, p, q in (("bottom", "a", "b"), ("right", "b", "c"), ("top", "c", "d"), ("left", "d", "a")):
        s.line(name, p, q)
    s.horizontal("bottom")
    s.horizontal("top")
    s.vertical("right")
    s.vertical("left")
    s.distance("a", "b", "width", name="width")
    if with_height:
        s.distance("b", "c", "height", name="height")
    s.profile(["bottom", "right", "top", "left"])
    return s


def test_rough_sketch_solves_to_its_dimensions():
    result = rectangle().solve(width=40, height=20)
    assert result.ok and result.dof == 0
    assert result.points["c"] == pytest.approx((40, 20))
    assert result.face().area == pytest.approx(800)


def test_dimensions_are_parameters_that_can_change():
    s = rectangle()
    assert s.solve(width=40, height=20).face().area == pytest.approx(800)
    assert s.solve(width=120, height=5).face().area == pytest.approx(600)


def test_missing_dimension_names_what_is_loose():
    result = rectangle(with_height=False).solve(width=40)
    assert not result.ok and result.dof == 1
    assert result.loose == ["c", "d"]
    assert "c, d can still move" in str(result)
    with pytest.raises(ValueError, match="can still move"):
        result.face()


def test_clashing_constraints_are_named():
    s = rectangle()
    s.distance("d", "c", 45, name="top width")
    result = s.solve(width=40, height=20)
    assert not result.ok
    assert {"width", "top width"} <= set(result.conflicts)
    assert "top width" in str(result)


def test_impossible_dimensions_are_never_a_nearest_guess():
    s = Sketch()
    s.point("a", 0, 0, fixed=True)
    s.point("b", 10, 0, fixed=True)
    s.point("c", 5, 5)
    s.distance("a", "c", 2, name="ac")
    s.distance("b", "c", 3, name="bc")  # 2 + 3 can't span 10
    result = s.solve()
    assert not result.ok and "couldn't solve" in str(result)


def test_missing_parameter_value_is_an_error():
    with pytest.raises(ValueError, match="height"):
        rectangle().solve(width=40)


def test_unknown_names_are_errors():
    s = rectangle()
    with pytest.raises(ValueError, match="unknown"):
        s.horizontal("diagonal")
    with pytest.raises(ValueError, match="already"):
        s.point("a", 1, 1)
