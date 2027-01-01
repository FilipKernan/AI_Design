import itertools
import json
import random
import subprocess
import sys
from pathlib import Path

import pytest

from designcheck import EXPLAIN, Design, DesignError, N, Nm, g, kg, m, mm, s

EXAMPLE = Path(__file__).parent.parent / "examples" / "balancer.py"


def codes(result):
    return [d.code for d in result.diagnostics]


def simple(gap=5, tol=0):
    d = Design("simple")
    a = d.param("a", 20 * mm, min=10 * mm, max=40 * mm, tol=tol * mm if tol else 0, step=1 * mm)
    b = d.param("b", 15 * mm, min=10 * mm, max=40 * mm, step=1 * mm)
    d.require(a - b >= gap * mm, "gap")
    return d, a, b


# Units
def test_units_convert():
    assert (1 * m).number() == 1000 and (2 * kg).number() == 2000
    assert (1 * N * (1 * m)).number() == pytest.approx((1 * Nm).number())
    assert (1 * kg * (1 * m / s**2)).number() == pytest.approx((1 * N).number())


@pytest.mark.parametrize("make, words", [
    (lambda: 1 * mm + 1 * g, "add length and mass"),
    (lambda: 5 * mm + 5, "add length and plain number"),
    (lambda: 1 * mm >= 1 * s, "compare length and time"),
])
def test_unit_mistakes(make, words):
    with pytest.raises(DesignError, match=words) as e:
        make()
    assert e.value.code == "D001" and e.value.span.file == __file__


def test_chained_limits_are_refused():
    with pytest.raises(DesignError, match="true or false"):
        1 * mm < 2 * mm < 3 * mm


# Requirements
def test_passing_design():
    d, *_ = simple()
    assert d.check().ok and codes(d.check()) == []


def test_failure_names_line_values_and_fix():
    d, *_ = simple(gap=8)
    r = d.check()
    diag = r.diagnostics[0]
    assert codes(r) == ["D020"] and "d.require" in diag.spans[0].text
    assert (diag.data["value"], diag.data["limit"]) == (5, 8)
    assert {(f.param, f.value) for f in diag.fixes} == {("a", 23), ("b", 12)}
    for f in diag.fixes:
        assert d.check(**{f.param: f.value}).ok


def test_tolerance_failure():
    assert simple(gap=5, tol=0)[0].check().ok
    r = simple(gap=5, tol=0.3)[0].check()
    assert codes(r) == ["D021"] and r.diagnostics[0].data["value"] == pytest.approx(4.7)
    assert simple(gap=5, tol=0.3)[0].check(a=21).ok


def test_conflict_lists_only_guilty_lines():
    d, a, b = simple()
    d.require(a <= 18 * mm, "a must fit")
    d.require(b >= 16 * mm, "b must be strong")
    d.require(a >= 11 * mm, "harmless")
    r = d.check()
    assert codes(r) == ["D010"]
    assert [n.split(": ")[1] for n in r.diagnostics[0].notes[:3]] == ["gap", "a must fit", "b must be strong"]


def test_impossible_alone():
    d, a, _ = simple()
    d.require(a >= 50 * mm, "too big")
    assert "never be met" in d.check().diagnostics[0].message


def test_out_of_range():
    d, *_ = simple()
    assert "D022" in codes(d.check(a=45))


def test_fix_never_breaks_a_passing_limit():
    d, a, b = simple(gap=8)
    d.require(a <= 21 * mm, "a stays small")
    assert [(f.param, f.value) for f in d.check().diagnostics[0].fixes] == [("b", 12)]
    d.require(b >= 14 * mm, "b stays big")
    assert codes(d.check()) == ["D010"]


def test_says_when_no_single_change_works():
    d, a, b = simple(gap=12)
    d.require(a <= 25 * mm, "a stays small")
    d.require(b >= 13 * mm, "b stays big")
    diag = d.check(a=20, b=15).diagnostics[0]
    assert not diag.fixes and "change two together" in diag.help[0]
    assert d.check(a=25, b=13).ok


# Proofs
def test_proof_and_counterexample():
    d, a, b = simple()
    d.prove(a >= 15 * mm, "a is at least 15")
    d.prove(b <= 30 * mm, "b is at most 30")
    r = d.check()
    assert r.proven == ["a is at least 15"] and codes(r) == ["D030"]
    bad = r.diagnostics[0].data["counterexample"]
    assert bad["a"] - bad["b"] >= 5 - 1e-6 and bad["b"] > 30


def test_solver_agrees_with_brute_force():
    """Random designs: compare every answer with a dense numeric scan."""
    rng = random.Random(1)
    kinds = set()
    for _ in range(60):
        d = Design("random")
        v = {n: rng.randint(10, 30) for n in "xyz"}
        x, y, z = (d.param(n, v[n] * mm, min=5 * mm, max=40 * mm, step=1 * mm) for n in "xyz")
        k1, k2, k3 = rng.randint(1, 3), rng.randint(20, 900), rng.randint(-20, 40)
        d.require(x * y >= k2 * mm**2, "area")
        d.require(k1 * z - x >= k3 * mm, "offset")
        good = lambda e: e["x"] * e["y"] >= k2 and k1 * e["z"] - e["x"] >= k3
        r = d.check()
        assert r.ok is good(v)
        kinds.add(tuple(codes(r)))
        if "D010" in codes(r):
            assert not any(good(dict(zip("xyz", p))) for p in itertools.product(range(5, 41), repeat=3))
    assert len(kinds) >= 3


# Geometry
def test_measurements():
    d, a, b = simple()
    d.measured("area", lambda p: p.a * p.b, unit=mm**2, equals=a * b, within=1 * mm**2)
    assert d.check().ok
    d.measured("wrong model", lambda p: p.a * p.b * 0.9, unit=mm**2, equals=a * b, within=1 * mm**2)
    d.measured("too big", lambda p: p.a, unit=mm, max=10 * mm)
    d.measured("crash", lambda p: 1 / 0, unit=mm, max=10 * mm)
    assert codes(d.check()) == ["D041", "D040", "D042"]
    assert d.check(geometry=False).ok


def test_geometry_waits_for_errors():
    d, *_ = simple(gap=8)
    d.measured("never run", lambda p: 1 / 0, unit=mm, max=1 * mm)
    r = d.check()
    assert codes(r) == ["D020"] and r.skipped == ["never run"]


def test_all_codes_are_explained():
    source = (Path(__file__).parent.parent / "src/designcheck").glob("*.py")
    import re

    used = set(re.findall(r'"(D\d{3})"', "".join(f.read_text() for f in source)))
    assert used == set(EXPLAIN)


# Command line and the full loop
def run(*args):
    return subprocess.run([sys.executable, "-m", "designcheck.cli", *map(str, args)], capture_output=True, text=True)


def test_cli_reports_unit_error_with_line(tmp_path):
    f = tmp_path / "bad.py"
    f.write_text("from designcheck import *\nd = Design('x')\nw = d.param('w', 5*mm, min=1*mm, max=9*mm)\nd.require(w + 2 >= 5*mm, 'oops')\n")
    r = run(f, "--json")
    diag = json.loads(r.stdout)[0]["diagnostics"][0]
    # Exit 2: a design with a unit error couldn't be checked.
    assert r.returncode == 2 and diag["code"] == "D001" and diag["spans"][0]["line"] == 4


def test_feedback_loop_reaches_a_valid_robot(tmp_path):
    """Edit the file using only what the JSON says, as an LLM would, until it passes."""
    pytest.importorskip("printcheck")
    import re

    f = tmp_path / "robot.py"
    text = EXAMPLE.read_text().replace('"wheel_diameter", 70 * mm', '"wheel_diameter", 50 * mm').replace(
        '"robot_mass", 1.2 * kg', '"robot_mass", 2.5 * kg').replace('"plate_width", 120 * mm', '"plate_width", 90 * mm')
    f.write_text(text)
    for step in range(8):
        out = json.loads(run(f, "--json").stdout)[0]
        if out["ok"]:
            break
        fix = next(d for d in out["diagnostics"] if d["fixes"])["fixes"][0]
        value = fix["value"] / 1000 if fix["param"] == "robot_mass" else fix["value"]
        text, n = re.subn(rf'("{fix["param"]}", )[\d.]+', rf"\g<1>{value:g}", f.read_text())
        assert n == 1
        f.write_text(text)
    assert out["ok"] and 1 <= step <= 5


def test_a_nan_measurement_does_not_pass():
    d, a, b = simple()
    d.measured("wall", lambda p: float("nan"), unit=mm, min=5 * mm, max=10 * mm)
    r = d.check()
    assert not r.ok and codes(r) == ["D042"]


def test_couldnt_decide_is_not_a_pass(monkeypatch):
    import z3

    monkeypatch.setattr(z3.Solver, "check", lambda self, *a: z3.unknown)
    d, a, b = simple()
    r = d.check()
    assert "D031" in codes(r) and not r.ok and "all checks passed" not in str(r)


def divides(a):
    d = Design("divides")
    w = d.param("a", a * mm, min=5 * mm, max=20 * mm, step=1 * mm)
    d.require((100 * mm * mm) / (w - 10 * mm) >= 20 * mm, "ratio")
    return d


def test_division_by_zero_is_a_diagnostic():
    r = divides(10).check()
    assert not r.ok and "D002" in codes(r)


def test_suggesting_a_fix_skips_values_that_divide_by_zero():
    r = divides(19).check()
    assert codes(r) == ["D020"] and r.diagnostics[0].fixes


def test_cli_reports_a_python_error_in_the_design_file_without_a_traceback(tmp_path):
    f = tmp_path / "bad.py"
    f.write_text("from designcheck import *\nd = Design('x')\nw = d.param('w', 5*mm, min=1*mm, max=9*mm)\nabs(w)\n")
    r = run(f)
    assert r.returncode == 2
    assert "TypeError" in r.stderr and "Traceback" not in r.stderr


def test_a_design_file_on_another_windows_drive_still_renders(monkeypatch):
    def other_drive(*a, **k):
        raise ValueError("path is on mount 'C:', start on mount 'D:'")

    d = Design("x")
    w = d.param("w", 5 * mm, min=1 * mm, max=9 * mm)
    d.require(w >= 8 * mm, "wider")
    result = d.check()
    monkeypatch.setattr("os.path.relpath", other_drive)
    assert "test_designcheck.py:" in str(result)


def test_a_held_parameter_is_never_offered_as_the_fix():
    d = Design("x")
    width = d.param("width", 40 * mm, min=20 * mm, max=60 * mm, held=True)
    d.require(width <= 35 * mm, "fits the slot")
    [found] = d.check().diagnostics
    assert not found.fixes and "`width` is held" in " ".join(found.help)


def test_a_claim_is_judged_at_the_held_value_not_across_its_range():
    d = Design("x")
    width = d.param("width", 40 * mm, min=20 * mm, max=60 * mm, held=True)
    d.prove(width <= 45 * mm, "fits")
    assert d.check().ok, str(d.check())
    assert codes(d.check(width=46)) == ["D030"]


def test_requirements_that_a_held_value_rules_out_conflict():
    d = Design("x")
    width = d.param("width", 40 * mm, min=20 * mm, max=60 * mm, held=True)
    gap = d.param("gap", 5 * mm, min=1 * mm, max=10 * mm)
    d.require(width + gap <= 30 * mm, "fits the slot")
    assert codes(d.check()) == ["D010"]
