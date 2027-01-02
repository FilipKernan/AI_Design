"""Run every check on a harness, or on every harness in a Python file."""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

from cadcore.report import CheckRun, Diagnostic, Report, Verdict, run_checks

from .checks import Connections, Currents, Fuses, Voltages
from .model import Harness
from .route import Bends, Reach
from .spice import Ngspice


def check(harness: Harness, spice_check: bool = True) -> Report:
    kinds = [Connections, Voltages, Currents, Fuses, Reach, Bends, *([Ngspice] if spice_check else [])]
    return run_checks(harness.name, [kind(harness) for kind in kinds], () if spice_check else ("ngspice",))


def check_file(path: str, spice_check: bool = True) -> tuple[list[Harness], list[Report]]:
    """Runs the file, then checks every Harness it leaves behind."""
    try:
        file = Path(path).resolve(strict=True)
        sys.path.insert(0, str(file.parent))
        found = list({id(v): v for v in runpy.run_path(str(file)).values() if isinstance(v, Harness)}.values())
        if not found:
            raise ValueError(f"no Harness found in {path}")
        if len({h.name.casefold() for h in found}) != len(found):
            raise ValueError("two harnesses share a name")
    except (Exception, SystemExit) as e:  # the file is a program, so anything can go wrong in it
        bad = Diagnostic("W003", Verdict.UNKNOWN, f"{type(e).__name__}: {e}", method="static", source="input",
                         fix="correct the harness file, then run the check again")
        return [], [Report(path, (CheckRun("input", "static", (bad,)),))]
    return found, [check(h, spice_check) for h in found]
