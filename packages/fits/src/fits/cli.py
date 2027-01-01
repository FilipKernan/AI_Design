"""Command line: fits coupon | learn | size. Results print as JSON."""
from __future__ import annotations

import argparse
import json
import sys

from cadcore.profiles import ALIASES

from .coupon import printers
from .run import FAILURES, coupons, learned, refusal, sized
from .sizing import fit_table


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
            out = coupons(a.printer, a.filament, a.config, a.out)
        elif a.cmd == "learn":
            out = learned(a.sheets, a.out)
        else:
            out = sized(a.part, a.fit, a.printer, a.filament, a.kind, a.direction, a.calibration)
    except FAILURES as err:
        report = refusal(a.cmd, err)
        print(json.dumps({**report.to_dict(), "error": str(err)}), file=sys.stderr)
        return report.exit_code
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
