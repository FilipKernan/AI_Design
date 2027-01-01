"""A sketch result speaks the shared report."""
from cadcore.report import Verdict

from sketchsolve import SketchResult


def result(**changes):
    return SketchResult(**{"dof": 0, "loose": [], "conflicts": [], "points": {}, "radii": {}, **changes})


def test_each_outcome_has_its_verdict_and_code():
    for changes, verdict, codes in [
        ({}, Verdict.PASS, []),
        ({"conflicts": ["width"]}, Verdict.FAIL, ["S001"]),
        ({"dof": 1, "loose": ["a"]}, Verdict.FAIL, ["S002"]),
        ({"problem": "the outline crosses itself"}, Verdict.FAIL, ["S003"]),
        ({"unsolved": True}, Verdict.UNKNOWN, ["S004"]),
    ]:
        report = result(**changes).to_report()
        assert (report.verdict, [d.code for d in report.diagnostics]) == (verdict, codes)
        assert all(d.fix for d in report.diagnostics)
