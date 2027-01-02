"""Command line: harnesscheck harness.py. Runs the file and checks every Harness in it."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from cadcore.report import Verdict, worst

from .run import check_file
from .wireviz import to_wireviz


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="harnesscheck", description="Check every Harness in a Python file. This runs it.")
    p.add_argument("file")
    p.add_argument("--json", action="store_true")
    p.add_argument("--no-spice", action="store_true", help="skip the ngspice cross-check")
    p.add_argument("--wireviz", metavar="DIR", help="also write WireViz YAML here")
    a = p.parse_args(argv)
    harnesses, reports = check_file(a.file, not a.no_spice)
    if a.wireviz and harnesses:
        Path(a.wireviz).mkdir(parents=True, exist_ok=True)
        for h in harnesses:
            (Path(a.wireviz) / f"{h.name}.yml").write_text(to_wireviz(h), encoding="utf-8")
    print("[" + ",\n".join(r.to_json() for r in reports) + "]" if a.json else "\n\n".join(map(str, reports)))
    return {Verdict.PASS: 0, Verdict.FAIL: 1, Verdict.UNKNOWN: 2}[worst(r.verdict for r in reports)]


if __name__ == "__main__":
    sys.exit(main())
