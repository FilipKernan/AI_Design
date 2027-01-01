from __future__ import annotations

import argparse
import sys

from cadcore.report import Verdict, worst

from .design import EXPLAIN
from .run import CannotCheck, check_file, verdict


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="designcheck", description="Check every Design in a Python file. This runs the file.")
    p.add_argument("file", nargs="?")
    p.add_argument("--fast", action="store_true", help="skip geometry, for use after every edit")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--sweep", action="store_true", help="build each design at its range limits and random sizes")
    mode.add_argument("--odds", action="store_true", help="how often parts within tolerance meet the requirements")
    p.add_argument("--json", action="store_true")
    p.add_argument("--explain", metavar="CODE", help="explain an error code")
    a = p.parse_args(argv)
    if a.explain:
        print(EXPLAIN.get(a.explain.upper(), f"no such code: {a.explain}"))
        return 0 if a.explain.upper() in EXPLAIN else 2
    try:
        results = check_file(a.file, a.fast, "sweep" if a.sweep else "odds" if a.odds else "check")
    except CannotCheck as e:
        print(f"designcheck: {e}", file=sys.stderr)
        return 2
    if a.json:
        print("[" + ",\n".join(r.to_json() for r in results) + "]")
    else:
        print("\n\n".join(map(str, results)))
    verdicts = worst(map(verdict, results))
    return {Verdict.PASS: 0, Verdict.FAIL: 1, Verdict.UNKNOWN: 2}[verdicts]


if __name__ == "__main__":
    sys.exit(main())
