"""Command line: fits coupon | learn | size. Results print as JSON."""
from __future__ import annotations

import argparse
import json
import sys

from cadcore.profiles import ALIASES
from cadcore.report import CheckRun, Diagnostic, Report, Verdict

from .calibrate import learn
from .coupon import load_config, printers, write_coupons
from .sizing import FitError, drawn_size, fit_table, load_calibration


def _report(command: str, err: Exception) -> Report:
    """A refused fit is a fail. Anything else means the command couldn't run, which is unknown."""
    if isinstance(err, FitError):
        found = Diagnostic("F001", Verdict.FAIL, str(err), method="measured", source="calibration",
                           fix="print and measure a coupon that covers this size, or choose a looser fit")
    else:
        found = Diagnostic("F002", Verdict.UNKNOWN, str(err), method="static", source="input",
                           fix="correct the file or value named, then run the command again")
    return Report(f"fits {command}", (CheckRun("fit", found.method, (found,)),))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="fits", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("coupon", help="write printable coupons and a blank measurement sheet")
    c.add_argument("--config", default="config/coupon.yaml")
    c.add_argument("--out", default="out")
    le = sub.add_parser("learn", help="turn filled-in sheets into calibration files")
    le.add_argument("sheets", nargs="+")
    le.add_argument("--out", default="calibration")
    s = sub.add_parser("size", help="size to draw for a real part")
    s.add_argument("part", type=float, help="measured part size, mm")
    s.add_argument("--fit", choices=list(fit_table()), required=True)
    s.add_argument("--kind", choices=["hole", "peg", "slot"], default="hole")
    s.add_argument("--direction", choices=["flat", "upright"], default="flat")
    s.add_argument("--calibration", default="calibration")
    short = {full: name for name, full in ALIASES.items()}
    for q in (c, s):
        q.add_argument("--printer", choices=list(printers()), type=lambda n: short.get(n, n), required=True,
                       help="short or full name, such as p1p or bambu_p1p")
        q.add_argument("--filament", default="petg")
    a = p.parse_args(argv)
    try:
        if a.cmd == "coupon":
            out = {"files": [str(f) for f in write_coupons(load_config(a.config), a.printer, a.filament, a.out)]}
        elif a.cmd == "learn":
            out = {"files": [str(f) for f in learn(a.sheets, a.out)]}
        else:
            cal = load_calibration(a.printer, a.filament, a.calibration)
            out = drawn_size(a.part, a.fit, a.kind, a.direction, cal).as_dict()
    except (ValueError, OSError) as err:
        report = _report(a.cmd, err)
        print(json.dumps({**report.to_dict(), "error": str(err)}), file=sys.stderr)
        return report.exit_code
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
