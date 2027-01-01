"""Command line: drawbrief check | confirm. Parses, calls and prints."""
from __future__ import annotations

import argparse
import sys

from cadcore.report import CheckRun, Diagnostic, Report, Verdict

from .brief import Brief, confirm_in_file


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="drawbrief", description="Check and settle what was read from a part's drawings.")
    sub = p.add_subparsers(dest="cmd", required=True)
    check = sub.add_parser("check", help="list every value that is still open")
    check.add_argument("brief")
    check.add_argument("--json", action="store_true")
    confirm = sub.add_parser("confirm", help="settle one value and save the brief")
    confirm.add_argument("brief")
    confirm.add_argument("name")
    confirm.add_argument("value", type=float)
    a = p.parse_args(argv)
    try:
        if a.cmd == "confirm":
            confirm_in_file(a.brief, a.name, a.value)
            print(f"{a.name} = {a.value:g}")
            return 0
        brief = Brief.load(a.brief)
    except (ValueError, OSError) as e:
        if not getattr(a, "json", False):
            print(f"drawbrief: {e}", file=sys.stderr)
            return 2
        failed = Diagnostic("I000", Verdict.UNKNOWN, str(e), method="static", source="input",
                            fix="correct the file named, then run the command again")
        report = Report(a.brief, (CheckRun("input", "static", (failed,)),))
    else:
        report = brief.report()
    print(report.to_json() if a.json else report)
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
