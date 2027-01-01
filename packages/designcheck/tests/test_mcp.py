import asyncio
import json

import pytest
import trimesh

from designcheck.cli import main
from designcheck.mcp_server import server

DESIGN = "from designcheck.design import Design\nfrom designcheck.expr import mm\nd = Design('plate')\n" \
         "w = d.param('w', 10 * mm, min=5 * mm, max=30 * mm)\nd.require(w >= {least} * mm, 'wide')\n"


def call(name, **args):
    reply = asyncio.run(server.call_tool(name, args))
    return json.loads(reply.content[0].text)


@pytest.mark.parametrize("least,verdict,code", [(5, "pass", 0), (20, "fail", 1)])
def test_the_command_line_and_mcp_give_the_same_verdict(tmp_path, capsys, least, verdict, code):
    f = tmp_path / "plate.py"
    f.write_text(DESIGN.format(least=least))
    assert main([str(f), "--json"]) == code
    from_cli, = json.loads(capsys.readouterr().out)
    from_mcp = call("check_design", file_path=str(f))
    assert from_mcp["verdict"] == verdict and from_mcp["designs"] == [from_cli]


@pytest.mark.parametrize("text", [None, "x = 1\n", "raise RuntimeError('boom')\n", "def ("],
                         ids=["no file", "no design", "raises", "not python"])
def test_a_design_that_cannot_be_checked_is_unknown_and_says_how_to_fix_it(tmp_path, text):
    f = tmp_path / "broken.py"
    if text is not None:
        f.write_text(text)
    out = call("check_design", file_path=str(f))
    assert out["verdict"] == "unknown" and out["diagnostics"][0]["fix"]


def boxes(tmp_path, apart):
    paths = {}
    for name, x in (("base", 0), ("arm", apart)):
        paths[name] = str(tmp_path / f"{name}.stl")
        trimesh.creation.box((10, 10, 10), trimesh.transformations.translation_matrix((x, 0, 0))).export(paths[name])
    return paths


@pytest.mark.parametrize("apart,verdict", [(30, "pass"), (5, "fail")])
def test_mcp_checks_part_files_for_clashes(tmp_path, apart, verdict):
    out = call("check_clashes", parts=boxes(tmp_path, apart))
    assert out["verdict"] == verdict
    assert [d["code"] for d in out["diagnostics"]] == ([] if verdict == "pass" else ["D060"])


def test_mcp_moves_the_joints(tmp_path):
    joint = {"name": "turn", "parent": "base", "child": "arm", "axis": [0, 0, 1], "limits": [0, 180]}
    parts = boxes(tmp_path, 30)
    parts["post"] = str(tmp_path / "post.stl")
    trimesh.creation.box((10, 10, 10), trimesh.transformations.translation_matrix((0, 30, 0))).export(parts["post"])
    joints = [joint, {**joint, "name": "fixed", "child": "post", "limits": [0, 0]}]
    out = call("check_clashes", parts=parts, joints=joints)
    assert out["verdict"] == "fail" and "turn" in out["diagnostics"][0]["message"]


@pytest.mark.parametrize("change", [{"parts": {}}, {"parts": {"a": "nowhere.stl", "b": "nowhere.stl"}},
                                    {"joints": [{"name": "turn"}]}, {"gap": -1}],
                         ids=["no parts", "no file", "half a joint", "negative gap"])
def test_bad_clash_input_is_unknown_and_says_how_to_fix_it(tmp_path, change):
    out = call("check_clashes", **{"parts": boxes(tmp_path, 30), **change})
    assert out["verdict"] == "unknown" and out["diagnostics"][0]["fix"]
