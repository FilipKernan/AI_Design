"""A confirmed brief becomes named parameters, and the CAD keeps every written dimension exact."""
import pytest
from build123d import Box
from designcheck import mm

from drawbrief.brief import Brief
from drawbrief.build import NotReady, build

BRACKET = {"part": "bracket", "values": [
    {"name": "width", "readings": [{"value": 40, "kind": "written", "view": "front"}]},
    {"name": "depth", "readings": [{"value": 2, "kind": "written", "view": "top"}], "unit": "cm"},
    {"name": "thickness", "readings": [{"value": 4, "kind": "written", "view": "side"}]},
]}


def shape(p):
    return Box(p.width, p.depth, p.thickness)


def design(brief):
    """The brief's design, checking each dimension of the part against the confirmed number."""
    d = build(brief)
    size = {"width": "X", "depth": "Y", "thickness": "Z"}
    for name, number in d.values().items():
        d.measured(name, lambda p, axis=size[name]: getattr(shape(p).bounding_box().size, axis), unit=mm,
                   equals=number * mm, within=0.001 * mm)
    return d


def test_every_written_dimension_is_exact_in_the_part():
    d = design(Brief.from_dict(BRACKET))
    assert d.values() == {"width": 40, "depth": 20, "thickness": 4}
    assert d.check().ok, str(d.check())


def test_changing_one_confirmed_dimension_rebuilds_the_part():
    d = design(Brief.from_dict(BRACKET).confirm("width", 55))
    assert d.values()["width"] == 55 and d.check().ok


@pytest.mark.parametrize("readings", [
    [],
    [{"value": 5, "kind": "written", "view": "front"}, {"value": 6, "kind": "written", "view": "top"}],
    [{"value": 5, "kind": "pixels", "view": "front"}],
])
def test_nothing_is_built_while_a_value_is_open(readings):
    values = [*BRACKET["values"], {"name": "hole", "readings": readings}]
    with pytest.raises(NotReady, match="hole") as refused:
        build(Brief.from_dict({"part": "bracket", "values": values}))
    assert not refused.value.report.ok


def test_a_written_dimension_is_never_offered_as_the_fix():
    d = build(Brief.from_dict(BRACKET))
    d.require(d["width"] <= 35 * mm, "fits the slot")
    [found] = d.check().diagnostics
    assert not found.fixes and "`width` is held" in " ".join(found.help)


def test_a_dimension_given_a_range_may_be_changed():
    values = [{**BRACKET["values"][0], "min": 20, "max": 60}]
    d = build(Brief.from_dict({"part": "bracket", "values": values}))
    d.require(d["width"] <= 35 * mm, "fits the slot")
    assert d.check().diagnostics[0].fixes
