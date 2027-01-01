"""Command line: intake check | confirm. Parses, calls and prints."""
from __future__ import annotations

import argparse
import sys

from cadcore.report import CheckRun, Diagnostic, Report, Verdict

from .brief import Brief


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="intake", description="Check and settle what was read from a part's drawings.")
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
        brief = Brief.load(a.brief)
        if a.cmd == "confirm":
            brief.confirm(a.name, a.value).save(a.brief)
            print(f"{a.name} = {a.value:g}")
            return 0
    except (ValueError, OSError) as e:
        if not getattr(a, "json", False):
            print(f"intake: {e}", file=sys.stderr)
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
