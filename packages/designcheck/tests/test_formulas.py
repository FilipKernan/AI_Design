import asyncio
import json
import math

import pytest
from cadcore.report import Verdict

from designcheck import formulas as f
from designcheck.mcp_server import server


def test_a_cantilevers_stress_and_sag_match_beam_theory():
    stress = f.cantilever_stress(force=10, length=100, width=10, thickness=5)
    assert stress.value == pytest.approx(6 * 10 * 100 / (10 * 5**2)) and stress.unit == "MPa"
    sag = f.cantilever_deflection(force=10, length=100, width=10, thickness=5, modulus=2100)
    assert sag.value == pytest.approx(10 * 100**3 / (3 * 2100 * 10 * 5**3 / 12)) and sag.unit == "mm"


def test_torques():
    assert f.holding_torque(mass=500, reach=100).value == pytest.approx(0.5 * 9.80665 * 100)
    flat = f.wheel_torque(mass=2000, wheel_radius=30, slope=0, rolling=0.02, wheels=2)
    assert flat.value == pytest.approx(2 * 9.80665 * 0.02 * 30 / 2)
    climbing = f.wheel_torque(mass=2000, wheel_radius=30, slope=10, rolling=0.02, wheels=2)
    turn = math.radians(10)
    assert climbing.value == pytest.approx(2 * 9.80665 * (math.sin(turn) + 0.02 * math.cos(turn)) * 30 / 2)


def test_thread_pullout_is_the_shear_area_times_strength():
    assert f.thread_pullout(diameter=3, engaged=6, shear_strength=20).value == pytest.approx(math.pi * 3 * 6 * 20)


def test_every_result_says_where_it_came_from():
    out = f.holding_torque(mass=500, reach=100)
    assert out.inputs == {"mass": 500, "reach": 100} and "mass × g × reach" in out.formula
    assert "mass=500" in str(out) and "N·mm" in str(out)


@pytest.mark.parametrize("call", [lambda: f.holding_torque(mass=-1, reach=10),
                                  lambda: f.holding_torque(mass=float("nan"), reach=10),
                                  lambda: f.cantilever_stress(10, 100, 0, 5),
                                  lambda: f.wheel_torque(1000, 30, 95, 0.02, 2),
                                  lambda: f.wheel_torque(1000, 30, 5, 0.02, 0),
                                  lambda: f.Limit(50, "MPa", "  ")])
def test_numbers_that_make_no_sense_or_have_no_source_are_refused(call):
    with pytest.raises(ValueError):
        call()


def limit(value, unit="MPa"):
    return f.Limit(value, unit, "PolyLite PETG data sheet V5.4, printed flat")


def test_within_the_safety_factor_passes_and_over_it_fails():
    stress = f.cantilever_stress(10, 100, 10, 5)  # 24 MPa
    assert f.judge(stress, limit(50.8), safety=2).verdict == Verdict.PASS
    report = f.judge(stress, limit(42.8), safety=2)
    found, = report.diagnostics
    assert report.verdict == Verdict.FAIL and found.code == "D090"
    assert found.value == pytest.approx(24) and found.limit == pytest.approx(21.4) and "data sheet" in found.source


def test_a_beam_too_stubby_or_bent_too_far_for_the_formula_is_unknown():
    for calc in (f.cantilever_stress(10, 20, 10, 5), f.cantilever_deflection(20, 100, 10, 3, 2100)):
        report = f.judge(calc, limit(1e6, calc.unit), safety=1)
        assert report.verdict == Verdict.UNKNOWN and report.diagnostics[0].code == "D091"


@pytest.mark.parametrize("bad", [{"safety": 0.5}, {"unit": "N"}])
def test_a_safety_factor_under_one_or_the_wrong_unit_is_refused(bad):
    with pytest.raises(ValueError):
        f.judge(f.cantilever_stress(10, 100, 10, 5), limit(50, bad.get("unit", "MPa")), safety=bad.get("safety", 2))


def call(**args):
    reply = asyncio.run(server.call_tool("calculate", args))
    return json.loads(reply.content[0].text)


def test_mcp_calculates_and_judges():
    inputs = {"mass": 500, "reach": 100}
    plain = call(formula="holding_torque", inputs=inputs)
    assert plain["value"] == pytest.approx(490.3325) and plain["formula"]
    judged = call(formula="holding_torque", inputs=inputs, limit=400, unit="N·mm", source="servo sheet", safety=1)
    assert judged["verdict"] == "fail" and judged["result"]["value"] == plain["value"]


@pytest.mark.parametrize("args", [{"formula": "nope", "inputs": {}}, {"formula": "holding_torque", "inputs": {"mass": 1}},
                                  {"formula": "holding_torque", "inputs": {"mass": 1, "reach": 1}, "limit": 5}],
                         ids=["no such formula", "missing input", "limit without source"])
def test_mcp_refusals_are_unknown_and_say_how_to_fix(args):
    out = call(**args)
    assert out["verdict"] == "unknown" and out["diagnostics"][0]["fix"]


def test_a_pull_out_needs_more_margin_because_the_formula_is_an_upper_estimate():
    pull = f.thread_pullout(diameter=3, engaged=6, shear_strength=20)
    with pytest.raises(ValueError, match="at least 3"):
        f.judge(pull, limit(500, "N"), safety=2)
    assert f.judge(pull, limit(300, "N"), safety=3).verdict == Verdict.PASS


def test_a_pass_says_what_it_was_judged_against():
    report = f.judge(f.cantilever_stress(10, 100, 10, 5), limit(50.8), safety=2)
    name = report.checks[0].name
    assert "25.4 MPa" in name and "safety 2" in name and "data sheet" in name


def test_mcp_says_the_limit_source_and_safety_it_used():
    inputs = {"mass": 500, "reach": 100}
    out = call(formula="holding_torque", inputs=inputs, limit=2000, unit="N·mm", source="servo sheet")
    assert out["limit"] == {"value": 2000, "unit": "N·mm", "source": "servo sheet"} and out["safety"] == 2
    pull = call(formula="thread_pullout", inputs={"diameter": 3, "engaged": 6, "shear_strength": 20}, limit=100,
                unit="N", source="load cell")
    assert pull["verdict"] == "pass" and pull["safety"] == 3


@pytest.mark.parametrize("inputs", [{"force": 1e308, "length": 1e308, "width": 1, "thickness": 1},
                                    {"force": 1, "length": 1, "width": 1, "thickness": 1e-200}])
def test_numbers_too_big_or_small_to_work_with_are_refused(inputs):
    with pytest.raises(ValueError, match="too large or too small"):
        f.cantilever_stress(**inputs)
    assert call(formula="cantilever_stress", inputs=inputs)["verdict"] == "unknown"
