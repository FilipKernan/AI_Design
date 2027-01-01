"""Command line: printtune part.py -o out. Runs the file, tunes every Tune in it, prints the reports."""
from __future__ import annotations

import argparse
import hashlib
import json
import runpy
import sys
from dataclasses import asdict
from pathlib import Path

from cadcore.report import CheckRun, Diagnostic, Report, Verdict, worst

from .slicer import PrusaSlicer
from .tune import Tune, tune


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="printtune", description="Tune every Tune in a Python file. This runs the file.")
    p.add_argument("file")
    p.add_argument("-o", "--out", default="out")
    p.add_argument("--config", help="PrusaSlicer .ini exported from your own profile")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        source = hashlib.sha256(str(Path(a.file).resolve()).encode()).hexdigest()[:12]
        written = Path(a.out) / f".{Path(a.file).stem}-{source}.printtune.json"  # what this file made last time
        _forget(written)
        path = Path(a.file).resolve(strict=True)
        sys.path.insert(0, str(path.parent))
        studies = list({id(v): v for v in runpy.run_path(str(path)).values() if isinstance(v, Tune)}.values())
        if not studies:
            raise ValueError(f"no Tune found in {a.file}")
        names = [s.name.casefold() for s in studies]
        if len(set(names)) != len(names):
            raise ValueError("two studies share a name, so one would overwrite the other")
        results = [tune(s, PrusaSlicer(printer=s.printer, filament=s.filament, config=a.config)) for s in studies]
        made = []
        for study, result in zip(studies, results):
            if result.report.verdict != Verdict.PASS:
                continue
            best = result.best
            Path(a.out).mkdir(parents=True, exist_ok=True)
            best.mesh.export(Path(a.out) / f"{study.name}.stl")
            chosen = {**asdict(best.settings), "params": best.params, "grams": round(best.grams, 2),
                      "minutes": best.use.minutes if a.config else None,
                      "cm3_by_type": {k: round(v, 3) for k, v in best.use.by_type.items()},
                      "turn": [[round(float(v), 6) for v in row] for row in best.matrix[:3, :3]]}
            (Path(a.out) / f"{study.name}.settings.json").write_text(json.dumps(chosen, indent=2), encoding="utf-8")
            made += [f"{study.name}.stl", f"{study.name}.settings.json"]
        if made:
            written.write_text(json.dumps(made), encoding="utf-8")
        reports = [r.report for r in results]
    except (Exception, SystemExit) as e:  # the file is a program, so anything can go wrong in it
        found = Diagnostic("M000", Verdict.UNKNOWN, f"{type(e).__name__}: {e}", method="static", source="input",
                           fix="correct the file, then run it again")
        reports = [Report(a.file, (CheckRun("input", "static", (found,)),))]
    print("[" + ",\n".join(r.to_json() for r in reports) + "]" if a.json else "\n\n".join(map(str, reports)))
    return {Verdict.PASS: 0, Verdict.FAIL: 1, Verdict.UNKNOWN: 2}[worst(r.verdict for r in reports)]


def _forget(written: Path) -> None:
    """Delete the last run's files first, so a file that now fails can't leave them looking current."""
    if not written.is_file():
        return
    for name in json.loads(written.read_text(encoding="utf-8")):
        (written.parent / Path(name).name).unlink(missing_ok=True)
    written.unlink()


if __name__ == "__main__":
    sys.exit(main())
