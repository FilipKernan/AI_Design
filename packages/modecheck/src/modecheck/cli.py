"""Command line: modecheck part.py. Runs the file, checks every Study in it, prints the reports."""
from __future__ import annotations

import argparse
import json
import runpy
import sys
from pathlib import Path

from cadcore.report import CheckRun, Diagnostic, Report, Verdict, worst

from .modes import Result, Study, analyze


def as_dict(result: Result) -> dict:
    return {**result.report.to_dict(), "frequencies_hz": [round(f, 3) for f in result.frequencies]}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="modecheck", description="Check every Study in a Python file. This runs the file.")
    p.add_argument("file")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        path = Path(a.file).resolve(strict=True)
        sys.path.insert(0, str(path.parent))
        studies = list({id(v): v for v in runpy.run_path(str(path)).values() if isinstance(v, Study)}.values())
        if not studies:
            raise ValueError(f"no Study found in {a.file}")
        results = [analyze(s) for s in studies]
    except (Exception, SystemExit) as e:  # the file is a program, so anything can go wrong in it
        found = Diagnostic("V000", Verdict.UNKNOWN, f"{type(e).__name__}: {e}", method="static", source="input",
                           fix="correct the file, then run it again")
        results = [Result((), Report(a.file, (CheckRun("input", "static", (found,)),)))]
    if a.json:
        print(json.dumps([as_dict(r) for r in results], indent=2))
    else:
        print("\n\n".join(str(r.report) for r in results))
    return {Verdict.PASS: 0, Verdict.FAIL: 1, Verdict.UNKNOWN: 2}[worst(r.report.verdict for r in results)]


if __name__ == "__main__":
    sys.exit(main())
