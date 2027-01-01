import asyncio
import json

import pytest

from fits.cli import main
from fits.mcp_server import server


def call(name, **args):
    reply = asyncio.run(server.call_tool(name, args))
    return json.loads(reply.content[0].text)


def test_the_command_line_and_mcp_size_a_part_the_same(tmp_path, capsys):
    cal = str(tmp_path)
    assert main(["size", "8", "--fit", "loose", "--printer", "p1p", "--calibration", cal]) == 0
    from_cli = json.loads(capsys.readouterr().out)
    from_mcp = call("size_fit", part=8, fit="loose", printer="p1p", calibration=cal)
    assert from_mcp == from_cli


@pytest.mark.parametrize("change,verdict", [({"part": -1}, "unknown"), ({"printer": "nope"}, "unknown"),
                                            ({"fit": "nope"}, "unknown")])
def test_a_refusal_is_the_same_report_as_the_command_lines(tmp_path, change, verdict):
    out = call("size_fit", **{"part": 8, "fit": "loose", "printer": "p1p", "calibration": str(tmp_path), **change})
    assert out["verdict"] == verdict and out["diagnostics"][0]["fix"] and out["error"]


def test_mcp_writes_coupons(tmp_path):
    out = call("write_coupons", printer="p1p", config="config/coupon.yaml", out=str(tmp_path))
    assert out["files"] and all((tmp_path / f.split("/")[-1].split("\\")[-1]).exists() for f in out["files"])


def test_mcp_refuses_sheets_that_are_not_there(tmp_path):
    out = call("learn_calibration", sheets=[str(tmp_path / "missing.yaml")], out=str(tmp_path))
    assert out["verdict"] == "unknown" and "missing.yaml" in out["error"]
