"""Command line: organicpart part.py -o out. Runs the file, builds every Recipe in it, prints the reports."""
from __future__ import annotations

import argparse
import runpy
import sys
from pathlib import Path

from cadcore.outputs import Outputs
from cadcore.report import CheckRun, Diagnostic, Report, Verdict, worst

from .part import Recipe, build


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="organicpart", description="Build every Recipe in a Python file. This runs the file.")
    p.add_argument("file")
    p.add_argument("-o", "--out", default="out")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        outputs = Outputs(a.out, a.file, "organicpart")
        outputs.forget()
        path = Path(a.file).resolve(strict=True)
        sys.path.insert(0, str(path.parent))
        recipes = list({id(v): v for v in runpy.run_path(str(path)).values() if isinstance(v, Recipe)}.values())
        if not recipes:
            raise ValueError(f"no Recipe found in {a.file}")
        names = [r.name.casefold() for r in recipes]
        if len(set(names)) != len(names):
            raise ValueError("two recipes share a name, so one would overwrite the other")
        results = [build(r) for r in recipes]
        made = []
        for recipe, result in zip(recipes, results):
            target = Path(a.out) / f"{recipe.name}.stl"
            if result.mesh is None:
                target.unlink(missing_ok=True)  # never leave an older one looking current
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            result.mesh.export(target)
            made.append(target.name)
        outputs.record(made)
        reports = [r.report for r in results]
    except (Exception, SystemExit) as e:  # the file is a program, so anything can go wrong in it
        found = Diagnostic("H000", Verdict.UNKNOWN, f"{type(e).__name__}: {e}", method="static", source="input",
                           fix="correct the file, then run it again")
        reports = [Report(a.file, (CheckRun("input", "static", (found,)),))]
    print("[" + ",\n".join(r.to_json() for r in reports) + "]" if a.json else "\n\n".join(map(str, reports)))
    return {Verdict.PASS: 0, Verdict.FAIL: 1, Verdict.UNKNOWN: 2}[worst(r.verdict for r in reports)]


if __name__ == "__main__":
    sys.exit(main())
