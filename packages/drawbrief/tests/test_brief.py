"""A brief says, for every value, whether it was read, guessed, conflicting or missing."""
import pytest
from cadcore.report import Verdict

from drawbrief.brief import Brief


def brief(*values):
    return Brief.from_dict({"part": "bracket", "values": list(values)})


def value(name, *readings, **extra):
    return {"name": name, "readings": [dict(zip(("value", "kind", "view"), r)) for r in readings], **extra}


def statuses(b):
    return {v.name: v.status for v in b.values}


def test_a_written_dimension_is_read_exactly():
    b = brief(value("width", (40, "written", "front"), (40, "written", "top")))
    assert statuses(b) == {"width": "read"} and b.values[0].number == 40


def test_two_views_that_disagree_are_reported_never_averaged():
    b = brief(value("width", (40, "written", "front"), (42, "written", "top")))
    assert statuses(b) == {"width": "conflicting"} and b.values[0].number is None
    report = b.report()
    [found] = report.diagnostics
    assert report.verdict == Verdict.FAIL and found.code == "I001"
    assert "40 mm in front" in found.message and "42 mm in top" in found.message and found.fix


def test_a_written_dimension_beats_one_measured_from_pixels():
    b = brief(value("width", (43, "pixels", "photo"), (40, "written", "front")))
    assert statuses(b) == {"width": "read"} and b.values[0].number == 40


def test_a_size_from_pixels_is_a_guess_and_needs_a_written_dimension_for_scale():
    guess = value("height", (12, "pixels", "front"))
    assert statuses(brief(guess)) == {"height": "missing"}
    b = brief(guess, value("width", (40, "written", "front")))
    assert statuses(b) == {"height": "guessed", "width": "read"}
    assert b.report().verdict == Verdict.UNKNOWN  # a guess is yours to settle


def test_a_value_nobody_gave_is_asked_for():
    report = brief(value("hole")).report()
    [found] = report.diagnostics
    assert (report.verdict, found.code) == (Verdict.UNKNOWN, "I002") and "hole" in found.message


def test_confirming_settles_a_value_without_changing_the_original():
    b = brief(value("width", (40, "written", "front"), (42, "written", "top")))
    settled = b.confirm("width", 42)
    assert statuses(settled) == {"width": "confirmed"} and settled.values[0].number == 42
    assert statuses(b) == {"width": "conflicting"}
    assert settled.report().verdict == Verdict.PASS


def test_a_brief_survives_saving_and_loading(tmp_path):
    b = brief(value("width", (40, "written", "front"), min=30, max=60)).confirm("width", 41)
    b.save(tmp_path / "b.yaml")
    assert Brief.load(tmp_path / "b.yaml") == b


@pytest.mark.parametrize("bad,says", [
    (value("2wide", (40, "written", "front")), "name"),
    (value("width", (float("nan"), "written", "front")), "width"),
    (value("width", (-4, "written", "front")), "width"),
    (value("width", (40, "guess", "front")), "kind"),
    (value("width", (40, "written", "front"), unit="furlong"), "unit"),
    (value("width", (40, "written", "front"), colour="red"), "colour"),
    (value("width", (40, "written", "front"), min=50, max=60), "width"),
])
def test_bad_input_is_refused_with_the_reason(bad, says):
    with pytest.raises(ValueError, match=says):
        brief(bad)


def test_a_name_given_twice_is_refused():
    with pytest.raises(ValueError, match="twice"):
        brief(value("width"), value("width"))


@pytest.mark.parametrize("name,number", [("depth", 4), ("width", float("inf")), ("width", 0)])
def test_a_bad_confirmation_is_refused(name, number):
    with pytest.raises(ValueError):
        brief(value("width")).confirm(name, number)


GOOD = value("width", (40, "written", "front"))


@pytest.mark.parametrize("bad,says", [
    ({**GOOD, "name": None}, "name"),
    ({**GOOD, "name": ""}, "name"),
    ({**GOOD, "name": "class"}, "name"),
    ({**GOOD, "readings": 5}, "readings"),
    ({**GOOD, "unit": ["mm"]}, "unit"),
    ({**GOOD, "confirmed": int("9" * 400)}, "width"),
    ({**GOOD, "min": "small"}, "width"),
])
def test_bad_input_that_used_to_slip_through_is_refused(bad, says):
    with pytest.raises(ValueError, match=says):
        brief(bad)


@pytest.mark.parametrize("part", [None, "", ["a"]])
def test_a_brief_needs_the_parts_name(part):
    with pytest.raises(ValueError, match="part"):
        Brief.from_dict({"part": part, "values": [GOOD]})


def test_a_rejected_pixel_reading_does_not_widen_the_range():
    b = brief(value("width", (400, "pixels", "photo"), (40, "written", "front")))
    assert b.values[0].limits == (20, 60)


def test_a_range_with_no_room_is_refused_when_read():
    with pytest.raises(ValueError, match="leave them out"):
        brief({**GOOD, "min": 40, "max": 40})
