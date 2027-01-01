import asyncio
import json

import pytest
import trimesh
from cadcore.report import Verdict

from designcheck.access import HEX_KEYS, Insert, Screw, check_access
from designcheck.design import Design
from designcheck.expr import mm
from designcheck.mcp_server import server


def box(size, at):
    return trimesh.creation.box(size, trimesh.transformations.translation_matrix(at))


def plate(roof=None):
    """A 40 x 40 plate with a screw head at the middle of its top face, and perhaps a roof over it."""
    parts = {"plate": box((40, 40, 5), (0, 0, 2.5))}
    if roof is not None:
        parts["roof"] = box((40, 40, 2), (0, 0, roof + 1))
    return parts


SCREW = Screw("s1", head=(0, 0, 5), out=(0, 0, 1), size="M3")


def codes(report):
    return [d.code for d in report.diagnostics]


def test_the_hex_keys_are_the_iso_4762_sizes():
    assert [HEX_KEYS[s] for s in ("M2", "M2.5", "M3", "M4", "M5", "M6", "M8")] == [1.5, 2, 2.5, 3, 4, 5, 6]


def test_a_screw_in_the_open_is_reachable():
    report = check_access(plate(), [SCREW])
    assert report.verdict == Verdict.PASS and codes(report) == []


def test_a_roof_within_the_tools_length_blocks_it_and_says_which_part():
    report = check_access(plate(roof=20), [SCREW], length=50)
    found, = report.diagnostics
    assert found.code == "D100" and "s1" in found.message and "roof" in found.message
    assert found.location[2] == pytest.approx(21, abs=1.1)
    assert check_access(plate(roof=20), [SCREW], length=10).verdict == Verdict.PASS


def test_a_tool_that_only_grazes_a_wall_is_blocked_within_the_clearance():
    parts = plate()
    parts["wall"] = box((2, 40, 30), (1.6 + 1, 0, 20))  # its face is 1.6 mm from the screw's axis
    assert check_access(parts, [SCREW], clearance=0).verdict == Verdict.PASS  # the key's corners reach 1.44
    assert codes(check_access(parts, [SCREW], clearance=0.5)) == ["D100"]


def pocket():
    """A floor with a lip over one side, and a block that belongs under the lip."""
    return {"floor": box((30, 10, 2), (0, 0, 1)), "lip": box((10, 10, 2), (10, 0, 13)),
            "block": box((10, 10, 10), (10, 0, 7))}


def test_a_part_that_can_slide_in_passes_and_one_that_cannot_is_named():
    assert check_access(pocket(), inserts=[Insert("block", out=(-1, 0, 0), travel=30)]).verdict == Verdict.PASS
    report = check_access(pocket(), inserts=[Insert("block", out=(0, 0, 1), travel=20)])
    found, = report.diagnostics
    assert found.code == "D101" and "block" in found.message and "lip" in found.message
    assert report.checks[0].method == "sampled"


def test_parts_fitted_later_are_not_in_the_way():
    assert check_access(pocket(), inserts=[Insert("block", out=(0, 0, 1), travel=20, past=["floor"])]).verdict \
        == Verdict.PASS


@pytest.mark.parametrize("make", [
    lambda: Screw("s", (0, 0, 0), (0, 0, 0), "M3"), lambda: Screw("s", (0, 0, 0), (0, 0, 1), "M7"),
    lambda: Insert("a", (0, 0, 1), 0), lambda: check_access(plate()), lambda: check_access(plate(), [SCREW], length=0),
    lambda: check_access(plate(), inserts=[Insert("nope", (0, 0, 1), 5)]),
    lambda: check_access(plate(), inserts=[Insert("plate", (0, 0, 1), 5, past=["nope"])])])
def test_input_that_makes_no_sense_is_refused(make):
    with pytest.raises(ValueError):
        make()


def test_a_design_checks_access_as_its_sizes_change():
    d = Design("lid")
    d.param("height", 20 * mm, min=8 * mm, max=100 * mm)
    d.accessible("screws", lambda p: {"parts": plate(roof=p.height), "screws": [SCREW], "length": 50})
    result = d.check()
    assert [x.code for x in result.diagnostics] == ["D100"]
    assert d.check(height=80).diagnostics == []


def call(**args):
    reply = asyncio.run(server.call_tool("check_access", args))
    return json.loads(reply.content[0].text)


def test_mcp_checks_part_files(tmp_path):
    paths = {}
    for name, mesh in plate(roof=20).items():
        paths[name] = str(tmp_path / f"{name}.stl")
        mesh.export(paths[name])
    screw = {"name": "s1", "head": [0, 0, 5], "out": [0, 0, 1], "size": "M3"}
    out = call(parts=paths, screws=[screw])
    assert out["verdict"] == "fail" and out["diagnostics"][0]["code"] == "D100"
    assert call(parts=paths, screws=[{"name": "s1"}])["verdict"] == "unknown"


def test_a_check_that_cannot_run_inside_a_design_is_unknown_not_a_crash(monkeypatch):
    def broken(self):
        raise RuntimeError("kernel failed")

    monkeypatch.setattr("designcheck.access.ToolCheck.run", broken)
    d = Design("lid")
    d.accessible("screws", lambda p: {"parts": plate(), "screws": [SCREW]})
    report = d.check().to_report()
    assert report.verdict == Verdict.UNKNOWN and report.diagnostics[0].fix


def test_a_travel_too_short_to_be_out_still_finds_what_is_in_the_way():
    parts = {"block": box((10, 10, 10), (0, 0, 5)), "plate": box((10, 10, 2), (0, 0, 31))}
    report = check_access(parts, inserts=[Insert("block", out=(0, 0, 1), travel=5)])
    assert codes(report) == ["D101"]


@pytest.mark.parametrize("head", [(0, 0), (0, 0, float("nan")), (0, float("inf"), 0)])
def test_a_screw_head_that_is_not_a_point_is_refused(head):
    with pytest.raises(ValueError, match="head"):
        Screw("s", head, (0, 0, 1), "M3")


def test_a_part_cannot_be_in_its_own_way():
    with pytest.raises(ValueError, match="itself"):
        Insert("block", (0, 0, 1), 5, past=("block",))
