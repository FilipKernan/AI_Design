"""Command line: robotexport robot.py -o out. Runs the file, exports every Robot in it, prints the report."""
from __future__ import annotations

import argparse
import runpy
import sys
from pathlib import Path

from cadcore.report import CheckRun, Diagnostic, Report, Verdict, worst

from .export import export
from .model import Robot


def _failed(subject: str, message: str) -> Report:
    found = Diagnostic("R003", Verdict.UNKNOWN, message, method="static", source="input",
                       fix="correct the robot file, then run the export again")
    return Report(subject, (CheckRun("input", "static", (found,)),))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="robotexport", description="Export every Robot in a Python file. This runs the file.")
    p.add_argument("file")
    p.add_argument("-o", "--out", default="out")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        path = Path(a.file).resolve(strict=True)
        sys.path.insert(0, str(path.parent))
        robots = list({id(v): v for v in runpy.run_path(str(path)).values() if isinstance(v, Robot)}.values())
        if not robots:
            raise ValueError(f"no Robot found in {a.file}")
        names = [robot.name.casefold() for robot in robots]
        if len(set(names)) != len(names):
            raise ValueError("two robots share a name, so one would overwrite the other's files")
        reports = [export(robot, a.out) for robot in robots]
    except (Exception, SystemExit) as e:  # the robot file is a program, so anything can go wrong in it
        reports = [_failed(a.file, f"{type(e).__name__}: {e}")]
    print("[" + ",\n".join(r.to_json() for r in reports) + "]" if a.json else "\n\n".join(map(str, reports)))
    verdict = worst(r.verdict for r in reports)
    return {Verdict.PASS: 0, Verdict.FAIL: 1, Verdict.UNKNOWN: 2}[verdict]


if __name__ == "__main__":
    sys.exit(main())
