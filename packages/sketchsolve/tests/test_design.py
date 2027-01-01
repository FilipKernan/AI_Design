"""Sketch problems show up as designcheck errors."""
import pytest

from designcheck import Design, mm
from sketchsolve import Sketch


def square(extra=None):
    s = Sketch()
    s.point("a", 0, 0, fixed=True)
    s.point("b", 10, 1)
    s.line("ab", "a", "b")
    s.horizontal("ab")
    if extra != "loose":
        s.distance("a", "b", "side", name="side")
    if extra == "clash":
        s.distance("a", "b", 99, name="other side")
    return s


def design(extra=None):
    d = Design("plate")
    d.param("side", 10 * mm, min=5 * mm, max=50 * mm)
    sketch = square(extra)
    d.sketch("outline", sketch, lambda p: {"side": p.side})
    return d


def test_a_solved_sketch_passes():
    assert design().check().ok


@pytest.mark.parametrize("extra,code,words", [
    ("clash", "D070", "other side"), ("loose", "D071", "b can still move")])
def test_sketch_problems_become_diagnostics(extra, code, words):
    [found] = design(extra).check().diagnostics
    assert found.code == code and words in found.message


def test_a_flipped_sketch_has_its_own_code():
    s = Sketch()
    s.point("a", 0, 0, fixed=True)
    s.point("b", 10, 0)
    s.point("c", 5, 8)
    for name, p, q in (("ab", "a", "b"), ("bc", "b", "c"), ("ca", "c", "a")):
        s.line(name, p, q)
    s.offset("a", "b", dx=-10, dy=0)
    s.offset("a", "c", dx=5, dy=8)
    s.profile(["ab", "bc", "ca"])
    d = Design("plate")
    d.sketch("outline", s)
    [found] = d.check().diagnostics
    assert found.code == "D072" and "flipped" in found.message


def test_a_sketch_that_cannot_be_solved_is_not_a_pass():
    s = Sketch()
    s.point("a", 0, 0, fixed=True)
    s.point("b", 10, 0, fixed=True)
    s.point("c", 5, 5)
    s.distance("a", "c", 2)
    s.distance("b", "c", 3)
    d = Design("plate")
    d.sketch("outline", s)
    result = d.check()
    assert not result.ok and [x.code for x in result.diagnostics] == ["D073"]
