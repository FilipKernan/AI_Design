from __future__ import annotations

import argparse
import sys

from cadcore.report import CheckRun, Diagnostic, Report, Verdict

from .check import check
from .profiles import available


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="printcheck", description="Check a part for 3D-printing problems.")
    p.add_argument("part", nargs="?", help="STL, 3MF, OBJ, PLY or STEP file")
    p.add_argument("-p", "--printer", help="built-in name or .yaml profile")
    p.add_argument("-f", "--filament", help="built-in name or .yaml profile")
    p.add_argument("--nozzle", type=float, help="nozzle diameter in mm, replaces the profile's")
    p.add_argument("--layer", type=float, default=0.2, help="layer height in mm (default 0.2)")
    p.add_argument("--slice", action="store_true", help="also run PrusaSlicer for filament and support weight")
    p.add_argument("--infill", type=float, default=15, help="infill percent when slicing (default 15)")
    p.add_argument("--slicer-config", help="PrusaSlicer .ini from your own profile, needed for print time")
    p.add_argument("--json", action="store_true", help="print the full report as JSON")
    p.add_argument("--list", action="store_true", help="list built-in printers and filaments")
    a = p.parse_args(argv)
    if a.list:
        print("printers: ", ", ".join(available("printers")))
        print("filaments:", ", ".join(available("filaments")))
        return 0
    if not (a.part and a.printer and a.filament):
        p.error("give a part, --printer and --filament (see --list)")
    try:
        report = check(a.part, a.printer, a.filament, nozzle_diameter=a.nozzle, layer_height=a.layer,
                       slice=a.slice or bool(a.slicer_config), infill=a.infill, slicer_config=a.slicer_config)
    except Exception as e:  # whatever broke, the answer is "couldn't run", not a traceback
        if not a.json:
            print(f"printcheck: {e}", file=sys.stderr)
            return 2
        failed = Diagnostic("P000", Verdict.UNKNOWN, str(e), method="static", source="input",
                            fix="correct the file or setting named, then run the check again")
        report = Report(a.part, (CheckRun("input", "static", (failed,)),))
        print(report.to_json())
        return report.exit_code
    print(report.to_json() if a.json else report)
    return report.to_report().exit_code


if __name__ == "__main__":
    sys.exit(main())
