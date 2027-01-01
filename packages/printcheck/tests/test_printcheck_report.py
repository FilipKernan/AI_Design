"""printcheck speaks the shared report, and Python, the command line and MCP agree."""
import asyncio
import json

import pytest
import trimesh
from cadcore.report import Verdict

from printcheck import check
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
    assert report.skipped == ("orientation",)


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
