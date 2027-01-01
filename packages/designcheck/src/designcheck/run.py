"""What the command line and MCP both do, so they can't differ."""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

from cadcore.report import CheckRun, Diagnostic, Report, Verdict

from .design import Design, Result
from .design import Diagnostic as Finding
from .expr import DesignError


class CannotCheck(ValueError):
    """There is no design to give a verdict on."""


def check_file(file: str | None, fast: bool = False) -> list[Result]:
    """Every Design in a Python file, checked. This runs the file."""
    if not file or not Path(file).is_file():
        raise CannotCheck("give a Python file that defines a Design")
    path = Path(file).resolve()
    sys.path.insert(0, str(path.parent))
    try:
        designs = {id(v): v for v in runpy.run_path(str(path)).values() if isinstance(v, Design)}.values()
        results = [d.check(geometry=not fast) for d in designs]
    except DesignError as e:
        results = [Result(path.name, [Finding(e.code, "error", e.message, [e.span], [], [e.help] if e.help else [])],
                          [], [])]
    except Exception as e:  # the design file is a program, so anything can go wrong in it
        raise CannotCheck(f"{path.name}: {type(e).__name__}: {e}") from e
    finally:
        sys.path.remove(str(path.parent))
    if not results:
        raise CannotCheck(f"no Design found in {file}")
    return results


def undecided(subject: str, err: Exception, fix: str) -> Report:
    """The report for a check that couldn't run."""
    found = Diagnostic("C001", Verdict.UNKNOWN, str(err), method="static", source="input", fix=fix)
    return Report(subject, (CheckRun("input", "static", (found,)),))
