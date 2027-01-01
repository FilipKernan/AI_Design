import asyncio
import json

import pytest
from cadcore.report import Verdict

from designcheck.cli import main
from designcheck.design import Design
from designcheck.expr import mm
from designcheck.mcp_server import server
from designcheck.odds import odds


def fit(hole=8.2, tol=0.2, gap=0.0):
    """A peg in a hole, both made to plus or minus `tol`."""
    d = Design("peg")
    h = d.param("hole", hole * mm, min=7 * mm, max=10 * mm, tol=tol * mm if tol else 0)
    p = d.param("peg", 8 * mm, min=7 * mm, max=10 * mm, tol=tol * mm if tol else 0)
    d.require(h - p >= gap * mm, "the peg goes in")
    return d


def test_the_odds_match_the_sum_of_two_uniform_errors():
    # hole - peg is 0.2 plus a triangular error on -0.4..0.4, which is under -0.2 one time in eight.
    report = odds(fit(), samples=20000)
    found, = report.diagnostics
    assert found.code == "D092" and found.value == pytest.approx(0.875, abs=0.01) and found.limit == 0.99
    assert report.verdict == Verdict.FAIL and "the peg goes in" in found.message


def test_odds_that_are_good_enough_pass_and_say_what_they_are():
    report = odds(fit(), samples=5000, need=0.8)
    assert report.verdict == Verdict.PASS and report.diagnostics == []
    assert report.checks[-1].method == "sampled" and "% of 5000" in report.checks[-1].name


def test_the_same_seed_gives_the_same_odds():
    assert odds(fit(), samples=500).checks == odds(fit(), samples=500).checks


@pytest.mark.parametrize("design,why", [(fit(tol=0), "tolerance"), (Design("empty"), "requirement")])
def test_with_nothing_to_vary_or_meet_it_is_unknown(design, why):
    report = odds(design)
    found, = report.diagnostics
    assert report.verdict == Verdict.UNKNOWN and found.code == "D093" and why in found.message


@pytest.mark.parametrize("bad", [{"samples": 10}, {"need": 0}, {"need": 1.5}])
def test_too_few_samples_or_an_impossible_target_is_refused(bad):
    with pytest.raises(ValueError):
        odds(fit(), **bad)


SOURCE = """from designcheck.design import Design
from designcheck.expr import mm
d = Design('peg')
h = d.param('hole', 8.2 * mm, min=7 * mm, max=10 * mm, tol=0.2 * mm)
p = d.param('peg', 8 * mm, min=7 * mm, max=10 * mm, tol=0.2 * mm)
d.require(h - p >= 0 * mm, 'the peg goes in')
"""


def test_the_command_line_and_mcp_give_the_same_odds(tmp_path, capsys):
    f = tmp_path / "peg.py"
    f.write_text(SOURCE)
    assert main([str(f), "--odds", "--json"]) == 1
    from_cli, = json.loads(capsys.readouterr().out)
    reply = asyncio.run(server.call_tool("tolerance_odds", {"file_path": str(f)}))
    from_mcp = json.loads(reply.content[0].text)
    assert from_mcp["verdict"] == "fail" and from_mcp["designs"] == [from_cli]


def codes(report):
    return [d.code for d in report.diagnostics]


def broken(how):
    d = fit(tol=0.01)  # the requirement itself is met by every part
    if how == "measured":
        d.measured("built", lambda p: -1, unit=mm, min=0 * mm)
    elif how == "claim":
        d.prove(d["hole"] <= 9 * mm, "the hole stays small")
    else:
        d._params["hole"].default = 11.0
    return d


@pytest.mark.parametrize("how,code", [("measured", "D040"), ("claim", "D030"), ("range", "D022")])
def test_a_design_that_fails_its_check_does_not_pass_on_odds(how, code):
    report = odds(broken(how), samples=500)
    assert report.verdict == Verdict.FAIL and code in codes(report)


def test_failing_within_tolerance_is_left_to_the_odds_and_the_geometry_still_runs():
    d = fit()  # some parts don't fit, which `check` reports as D021
    d.measured("built", lambda p: -1, unit=mm, min=0 * mm)
    report = odds(d, samples=500, need=0.5)
    assert "D021" not in codes(report) and "D040" in codes(report)


def test_shares_show_two_decimals_so_a_near_miss_does_not_read_as_the_target():
    import re

    report = odds(fit(), samples=5000, need=1.0)
    for text in (report.checks[-1].name, report.diagnostics[-1].message):
        assert re.search(r"\d+\.\d\d%", text)
