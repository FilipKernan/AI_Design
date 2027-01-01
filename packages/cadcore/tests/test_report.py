import pytest

from cadcore.report import CheckRun, Diagnostic, Report, Severity, Verdict, run_checks

FAIL = Diagnostic("X1", Verdict.FAIL, "too thin", value=0.2, limit=0.8, unit="mm", fix="thicken the wall")
UNKNOWN = Diagnostic("X2", Verdict.UNKNOWN, "solver timed out", fix="simplify the formula")
WARNING = Diagnostic("X3", Verdict.PASS, "may sag", severity=Severity.WARNING)


def report(*diagnostics, skipped=()):
    return Report("part", (CheckRun("walls", "measured", tuple(diagnostics)),), skipped)


@pytest.mark.parametrize("found,verdict,code", [
    ((), Verdict.PASS, 0), ((WARNING,), Verdict.PASS, 0), ((FAIL,), Verdict.FAIL, 1),
    ((UNKNOWN,), Verdict.UNKNOWN, 2), ((UNKNOWN, FAIL), Verdict.FAIL, 1)])  # fail beats unknown
def test_verdict_and_exit_code(found, verdict, code):
    r = report(*found)
    assert (r.verdict, r.ok, r.exit_code) == (verdict, code == 0, code)


def test_skipped_checks_are_listed_and_do_not_affect_ok():
    r = report(skipped=("geometry",))
    assert r.ok and r.to_dict()["skipped"] == ["geometry"] and "skipped: geometry" in str(r)


def test_report_names_each_check_and_its_method():
    r = report(FAIL)
    data = r.to_dict()
    assert data["checks"] == [{"name": "walls", "method": "measured", "verdict": "fail"}]
    assert data["diagnostics"][0]["code"] == "X1" and data["diagnostics"][0]["severity"] == "error"
    assert "walls (measured): fail" in str(r) and "thicken the wall" in str(r)


@pytest.mark.parametrize("kwargs", [
    dict(verdict=Verdict.FAIL, severity=Severity.WARNING),          # a warning is a pass
    dict(verdict=Verdict.PASS, severity=Severity.ERROR),
    dict(verdict=Verdict.FAIL, value=float("nan")),                 # non-finite is never a plain failure
])
def test_inconsistent_diagnostics_are_refused(kwargs):
    with pytest.raises(ValueError):
        Diagnostic("X", message="m", **kwargs)


def test_unknown_method_is_refused():
    with pytest.raises(ValueError, match="method"):
        CheckRun("walls", "guessed")


class Walls:
    name, method = "walls", "measured"

    def __init__(self, thickness):
        self.thickness = thickness

    def run(self):
        return [] if self.thickness >= 0.8 else [FAIL]


class Broken:
    name, method = "broken", "measured"

    def run(self):
        raise RuntimeError("kernel failed")


def test_checks_share_one_interface():
    r = run_checks("part", [Walls(1.0), Walls(0.2)])
    assert [c.verdict for c in r.checks] == [Verdict.PASS, Verdict.FAIL]


def test_a_check_that_raises_is_unknown_not_a_traceback():
    r = run_checks("part", [Broken()])
    assert r.verdict == Verdict.UNKNOWN and "kernel failed" in r.diagnostics[0].message and r.diagnostics[0].fix
