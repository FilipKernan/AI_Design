from __future__ import annotations

import argparse
import runpy
import sys
from pathlib import Path

from cadcore.report import Verdict, worst

from .design import EXPLAIN, Design, Diagnostic, Result
from .expr import DesignError


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="designcheck", description="Check every Design in a Python file. This runs the file.")
    p.add_argument("file", nargs="?")
    p.add_argument("--fast", action="store_true", help="skip geometry, for use after every edit")
    p.add_argument("--json", action="store_true")
    p.add_argument("--explain", metavar="CODE", help="explain an error code")
    a = p.parse_args(argv)
    if a.explain:
        print(EXPLAIN.get(a.explain.upper(), f"no such code: {a.explain}"))
        return 0 if a.explain.upper() in EXPLAIN else 2
    if not a.file or not Path(a.file).is_file():
        print("designcheck: give a Python file that defines a Design", file=sys.stderr)
        return 2
    path = Path(a.file).resolve()
    sys.path.insert(0, str(path.parent))
    try:
        designs = {id(v): v for v in runpy.run_path(str(path)).values() if isinstance(v, Design)}.values()
        results = [d.check(geometry=not a.fast) for d in designs]
    except DesignError as e:
        results = [Result(path.name, [Diagnostic(e.code, "error", e.message, [e.span], [], [e.help] if e.help else [])], [], [])]
    except Exception as e:  # the design file is a program, so anything can go wrong in it
        print(f"designcheck: {path.name}: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if not results:
        print(f"designcheck: no Design found in {a.file}", file=sys.stderr)
        return 2
    if a.json:
        print("[" + ",\n".join(r.to_json() for r in results) + "]")
    else:
        print("\n\n".join(map(str, results)))
    verdicts = worst(r.to_report().verdict for r in results)
    return {Verdict.PASS: 0, Verdict.FAIL: 1, Verdict.UNKNOWN: 2}[verdicts]


if __name__ == "__main__":
    sys.exit(main())
