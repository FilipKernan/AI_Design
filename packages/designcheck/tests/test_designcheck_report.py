"""designcheck speaks the shared report."""
import json

import pytest
import z3
from cadcore.report import Verdict

from designcheck import Design, mm
from designcheck.cli import main
import designcheck.design as design_module


def design(low=5):
    d = Design("plate")
    w = d.param("w", low * mm, min=1 * mm, max=9 * mm)
    d.require(w >= 4 * mm, "wide enough")
    return d


def broken(d):
    def measure(p):
        raise RuntimeError("the shape didn't build")

    d.measured("height", measure, unit=mm, min=1 * mm)
    return d


@pytest.mark.parametrize("make,verdict", [
    (design, Verdict.PASS),
    (lambda: design(2), Verdict.FAIL),
    (lambda: broken(design()), Verdict.UNKNOWN),
])
def test_verdicts(make, verdict):
    assert make().check().to_report().verdict == verdict


def test_a_solver_timeout_is_unknown(monkeypatch):
    class TimesOut(z3.Solver):
        def check(self, *a):
            return z3.unknown

    monkeypatch.setattr(design_module, "_solver", TimesOut)
    report = design().check().to_report()
    assert report.verdict == Verdict.UNKNOWN and report.exit_code == 2


def test_every_check_is_named_with_its_method():
    d = design()
    d.measured("height", lambda p: 3, unit=mm, min=1 * mm)
    report = d.check().to_report()
    assert [(c.name, c.method) for c in report.checks] == [("requirements", "proven"), ("claims", "proven"),
                                                          ("height", "measured")]


def test_geometry_left_out_on_request_is_listed():
    d = broken(design())
    report = d.check(geometry=False).to_report()
    assert report.skipped == ("height",) and report.verdict == Verdict.PASS


def test_diagnostics_keep_their_line_and_say_how_to_fix():
    [found] = design(2).check().to_report().diagnostics
    assert found.code == "D020" and "test_designcheck_report.py:" in found.source and found.fix


@pytest.mark.parametrize("body,code", [
    ("", 0),
    ("d.require(w >= 8*mm, 'wider')\n", 1),
    ("d.measured('h', lambda p: 1/0, unit=mm, min=1*mm)\n", 2),
])
def test_command_line_exit_codes_and_shape(tmp_path, capsys, body, code):
    f = tmp_path / "d.py"
    f.write_text("from designcheck import *\nd = Design('x')\nw = d.param('w', 5*mm, min=1*mm, max=9*mm)\n" + body)
    assert main([str(f), "--json"]) == code
    [out] = json.loads(capsys.readouterr().out)
    assert out["verdict"] == ["pass", "fail", "unknown"][code] and "checks" in out


def test_the_fix_says_what_to_do_not_what_the_code_means():
    d = design()
    d.measured("height", lambda p: 3, unit=mm, min=4 * mm)
    [found] = d.check().to_report().diagnostics
    assert found.code == "D040" and found.fix.startswith("change")


def test_the_shared_report_works_for_a_file_on_another_windows_drive(monkeypatch):
    def other_drive(*a, **k):
        raise ValueError("path is on mount 'C:', start on mount 'D:'")

    result = design(2).check()
    monkeypatch.setattr("os.path.relpath", other_drive)
    [found] = result.to_report().diagnostics
    assert "test_designcheck_report.py:" in found.source


def test_geometry_checks_implement_the_shared_interface():
    d = design()
    d.measured("height", lambda p: 3, unit=mm, min=4 * mm)
    [check] = d._measures
    [found] = check.bound(d.values()).run()
    assert (check.name, check.method, found.code, found.verdict) == ("height", "measured", "D040", Verdict.FAIL)
