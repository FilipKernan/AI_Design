"""Command line: fits coupon | learn | size. Results print as JSON."""
from __future__ import annotations

import argparse
import json
import sys

from .calibrate import learn
from .coupon import load_config, printers, write_coupons
from .sizing import drawn_size, fit_table, load_calibration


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
    for q in (c, s):
        q.add_argument("--printer", choices=list(printers()), required=True)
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
        print(json.dumps({"error": str(err)}), file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
