import asyncio
import json

import pytest
from cadcore.report import Verdict

from designcheck.cli import main
from designcheck.design import Design
from designcheck.expr import mm
from designcheck.mcp_server import server
from designcheck.sweep import sweep


def plate(build, require=None):
    """A design whose one geometry check measures what `build` returns."""
    d = Design("plate")
    w = d.param("w", 20 * mm, min=10 * mm, max=40 * mm)
    h = d.param("h", 5 * mm, min=2 * mm, max=8 * mm)
    if require:
        d.require(require(w, h), "fits")
    d.measured("built", build, unit=mm, min=0 * mm)
    return d


def test_a_part_that_builds_everywhere_passes_and_is_only_sampled():
    report = sweep(plate(lambda p: p.w + p.h))
    assert report.verdict == Verdict.PASS and report.diagnostics == []
    assert [c.method for c in report.checks] == ["sampled"]


def test_the_limits_of_every_parameter_are_built():
    seen = []
    sweep(plate(lambda p: seen.append((p.w, p.h)) or 1), random=0)
    assert {(10, 2), (10, 8), (40, 2), (40, 8), (10, 5), (40, 5), (20, 2), (20, 8)} <= set(seen)


def test_a_part_that_only_breaks_at_one_corner_is_found_and_says_where():
    def build(p):
        if p.w == 10 and p.h == 8:
            raise ValueError("fillet failed")
        return 1

    report = sweep(plate(build))
    found, = report.diagnostics
    assert report.verdict == Verdict.FAIL and found.code == "D080"
    assert "w = 10 mm" in found.message and "h = 8 mm" in found.message and "fillet failed" in found.message


def test_a_check_that_fails_only_at_other_sizes_is_found_once_with_a_count():
    report = sweep(plate(lambda p: 25 - p.w))
    found, = report.diagnostics
    assert found.code == "D081" and "built" in found.message and found.value > 1


def test_sizes_the_requirements_rule_out_are_not_built():
    seen = []
    sweep(plate(lambda p: seen.append(p.w) or 1, require=lambda w, h: w <= 30 * mm))
    assert seen and max(seen) <= 30


def test_the_same_seed_builds_the_same_sizes():
    first, second = [], []
    sweep(plate(lambda p: first.append(p.w) or 1))
    sweep(plate(lambda p: second.append(p.w) or 1))
    assert first == second


@pytest.mark.parametrize("design,why", [
    (plate(lambda p: 1, require=lambda w, h: w >= 100 * mm), "no size"), (Design("empty"), "geometry")])
def test_with_nothing_to_build_it_is_unknown(design, why):
    report = sweep(design)
    found, = report.diagnostics
    assert report.verdict == Verdict.UNKNOWN and found.code == "D082" and why in found.message


def test_a_negative_number_of_random_sizes_is_refused():
    with pytest.raises(ValueError, match="random"):
        sweep(plate(lambda p: 1), random=-1)


BREAKS = """from designcheck.design import Design
from designcheck.expr import mm
d = Design('plate')
d.param('w', 20 * mm, min=10 * mm, max=40 * mm)
d.measured('built', lambda p: 30 - p.w, unit=mm, min=0 * mm)
"""


def test_the_command_line_and_mcp_sweep_the_same(tmp_path, capsys):
    f = tmp_path / "plate.py"
    f.write_text(BREAKS)
    assert main([str(f)]) == 0  # the size as written is fine
    capsys.readouterr()
    assert main([str(f), "--sweep", "--json"]) == 1
    from_cli, = json.loads(capsys.readouterr().out)
    reply = asyncio.run(server.call_tool("sweep_design", {"file_path": str(f)}))
    from_mcp = json.loads(reply.content[0].text)
    assert from_mcp["verdict"] == "fail" and from_mcp["designs"] == [from_cli]
