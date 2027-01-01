"""What the command line and MCP both do, so they can't differ."""
from __future__ import annotations

import json
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

from cadcore.report import CheckRun, Diagnostic, Report, Verdict, worst

from .design import Design, Result
from .design import Diagnostic as Finding
from .expr import DesignError
from .odds import odds
from .sweep import sweep


TIMEOUT = 600  # seconds one design file may take
FIX = "give the path of a Python file that runs and defines a Design"


class CannotCheck(ValueError):
    """There is no design to give a verdict on."""


def check_file(file: str | None, fast: bool = False, mode: str = "check") -> list:
    """Every Design in a Python file, checked, swept over its ranges, or sampled for odds. This runs the file."""
    if not file or not Path(file).is_file():
        raise CannotCheck("give a Python file that defines a Design")
    path = Path(file).resolve()
    sys.path.insert(0, str(path.parent))
    try:
        designs = {id(v): v for v in runpy.run_path(str(path)).values() if isinstance(v, Design)}.values()
        run = {"check": lambda d: d.check(geometry=not fast), "sweep": sweep, "odds": odds}[mode]
        results = [run(d) for d in designs]
    except DesignError as e:
        results = [Result(path.name, [Finding(e.code, "error", e.message, [e.span], [], [e.help] if e.help else [])],
                          [], [])]
    except (Exception, SystemExit) as e:  # the design file is a program, so anything can go wrong in it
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


def answer(file: str, fast: bool = False, mode: str = "check") -> dict:
    """The verdict on a design file, as data."""
    try:
        results = check_file(file, fast, mode)
    except CannotCheck as e:
        return undecided(file, e, FIX).to_dict()
    return {"verdict": worst(map(verdict, results)).value, "designs": [r.to_dict() for r in results]}


def verdict(result) -> Verdict:
    """A check gives a Result, a sweep or a file that couldn't be read as a design gives a Report or Result."""
    return (result.to_report() if isinstance(result, Result) else result).verdict


def answer_apart(file: str, fast: bool = False, mode: str = "check") -> dict:
    """`answer` in a process of its own, for a server that outlives the design.

    A fresh process sees edits to what the design imports, and the design can't end the server or write into
    what it sends.
    """
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "answer.json"
        try:
            done = subprocess.run([sys.executable, "-m", "designcheck.run", str(out), file, str(int(fast)), mode],
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT)
            if out.exists():
                return json.loads(out.read_text(encoding="utf-8"))
            why = f"the check ended without an answer (exit code {done.returncode})"
        except subprocess.TimeoutExpired:
            why = f"the check took over {TIMEOUT} seconds"
    return undecided(file, CannotCheck(why), FIX).to_dict()


if __name__ == "__main__":
    target, source, quick, mode = sys.argv[1:]
    Path(target).write_text(json.dumps(answer(source, quick == "1", mode)), encoding="utf-8")
