"""printcheck speaks the shared report, and Python, the command line and MCP agree."""
import asyncio
import json
import sys

import pytest
import trimesh
from cadcore.report import Verdict

from printcheck import check
from printcheck.check import CHECKS_RUN
from printcheck.cli import main
from printcheck.mcp_server import server

P1P, PLA = "bambu_p1p", "pla"
PARTS = {"pass": (20, 20, 20), "fail": (0.3, 30, 30)}


def test_report_names_every_check_and_its_method():
    report = check(trimesh.creation.box(PARTS["pass"]), P1P, PLA).to_report()
    assert report.verdict == Verdict.PASS
    assert {"mesh", "bed_fit", "overhang", "min_wall", "min_floor"} <= {c.name for c in report.checks}
    assert {c.method for c in report.checks} <= {"measured", "static"}


def test_errors_carry_a_code_and_a_fix():
    errors = [d for d in check(trimesh.creation.box(PARTS["fail"]), P1P, PLA).to_report().diagnostics
              if d.verdict == Verdict.FAIL]
    assert errors and all(d.code.startswith("P") and d.fix and d.source for d in errors)


def test_a_check_left_out_on_request_is_listed():
    report = check(trimesh.creation.box(PARTS["pass"]), P1P, PLA, orient=False).to_report()
    assert report.skipped == ("orientation", "slice")


def test_thickness_of_a_broken_mesh_is_unknown():
    part = trimesh.creation.box(PARTS["pass"])
    part.update_faces(range(len(part.faces) - 1))
    checks = {c.name: c.verdict for c in check(part, P1P, PLA).to_report().checks}
    assert checks["mesh"] == Verdict.FAIL
    assert checks["min_wall"] == checks["min_floor"] == Verdict.UNKNOWN


@pytest.mark.parametrize("verdict,size", PARTS.items())
def test_python_command_line_and_mcp_give_the_same_verdict(tmp_path, capsys, verdict, size):
    f = tmp_path / "part.stl"
    trimesh.creation.box(size).export(f)
    from_python = check(f, P1P, PLA).to_report().to_dict()
    code = main([str(f), "-p", P1P, "-f", PLA, "--json"])
    from_cli = json.loads(capsys.readouterr().out)
    reply = asyncio.run(server.call_tool("check_print", {"part_path": str(f), "printer": P1P, "filament": PLA}))
    from_mcp = json.loads(reply.content[0].text)
    for out in (from_cli, from_mcp):
        assert (out["verdict"], out["diagnostics"]) == (verdict, json.loads(json.dumps(from_python["diagnostics"])))
    assert code == {"pass": 0, "fail": 1}[verdict]


@pytest.mark.parametrize("name", ["layer_height", "nozzle_diameter", "infill"])
def test_a_setting_that_isnt_a_number_is_refused_up_front(name):
    with pytest.raises(ValueError, match=name):
        check(trimesh.creation.box(PARTS["pass"]), P1P, PLA, **{name: float("inf")})


def test_orientation_of_a_broken_mesh_is_unknown():
    part = trimesh.creation.box(PARTS["pass"])
    part.update_faces(range(len(part.faces) - 1))
    checks = {c.name: c.verdict for c in check(part, P1P, PLA).to_report().checks}
    assert checks["orientation"] == Verdict.UNKNOWN


def test_every_check_is_a_class_with_the_shared_interface():
    assert len(CHECKS_RUN) >= 8
    for cls in CHECKS_RUN:
        assert isinstance(cls, type) and cls.name and cls.method and callable(cls.run)


def test_a_check_that_breaks_is_unknown_not_a_crash(monkeypatch):
    def broke(self):
        raise RuntimeError("no rays")

    monkeypatch.setattr(CHECKS_RUN[0], "run", broke)
    assert check(trimesh.creation.box(PARTS["pass"]), P1P, PLA).to_report().verdict == Verdict.UNKNOWN


def test_command_line_errors_are_a_report_when_json_is_asked_for(capsys):
    assert main(["missing.stl", "-p", P1P, "-f", PLA, "--json"]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["verdict"] == "unknown" and out["diagnostics"][0]["fix"]


@pytest.mark.parametrize("measure", ["bed_placement", "overhangs", "thickness"])
def test_a_measurement_that_breaks_is_unknown_not_a_crash(monkeypatch, measure):
    def broke(*a, **k):
        raise RuntimeError("no rays")

    # `printcheck.check` is also the function, so reach the module by name
    monkeypatch.setattr(sys.modules["printcheck.check"], measure, broke)
    report = check(trimesh.creation.box(PARTS["pass"]), P1P, PLA)
    assert report.to_report().verdict == Verdict.UNKNOWN
    assert "no rays" in str(report) and json.loads(report.to_json())["verdict"] == "unknown"
