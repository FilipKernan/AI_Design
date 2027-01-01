"""Run PrusaSlicer as a separate program and read back its numbers."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

NAMES = ("prusa-slicer", "prusa-slicer-console", "PrusaSlicer")
MAC_APP = "/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer"
FILAMENT_DIAMETER = 1.75  # mm


def find_slicer() -> str:
    """PRINTCHECK_SLICER, then PATH, then the macOS app."""
    given = os.environ.get("PRINTCHECK_SLICER")
    for name in (given,) if given else (*NAMES, MAC_APP):
        if path := shutil.which(name):
            return path
    raise RuntimeError("PrusaSlicer not found. Install it, or set PRINTCHECK_SLICER to its path")


def _minutes(text: str) -> float:
    unit = {"d": 1440, "h": 60, "m": 1, "s": 1 / 60}
    return sum(int(n) * unit[u] for n, u in re.findall(r"(\d+)([dhms])", text))


def _run(exe: str, args: list[str], stl: Path, out: Path) -> dict:
    done = subprocess.run([exe, "--export-gcode", *args, "-o", str(out), str(stl)],
                          capture_output=True, text=True, timeout=600)
    if done.returncode or not out.exists():
        tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["no message"]
        raise RuntimeError(f"PrusaSlicer failed: {tail[0]}")
    text = out.read_text(errors="replace")
    volume = re.search(r"^; filament used \[cm3\] = ([\d.]+)", text, re.M)
    time = re.search(r"^; estimated printing time \(normal mode\) = (.+)$", text, re.M)
    if not volume:
        raise RuntimeError("PrusaSlicer gave no filament figure")
    return {"cm3": float(volume[1]), "min": _minutes(time[1]) if time else None}


def slice_part(mesh, printer, filament, layer_height: float, infill: float, config=None) -> dict:
    """Slice with and without support; the difference is the support weight.

    Without config, print settings are PrusaSlicer's defaults, so time_min is left empty:
    speeds differ too much between printers for a default to mean anything.
    """
    exe = find_slicer()
    x, y, z = printer.build_volume
    args = []
    if config:
        if not Path(config).is_file():
            raise FileNotFoundError(f"No such file: {config}")
        args += ["--load", str(config)]
    args += [
        f"--nozzle-diameter={printer.nozzle_diameter}", f"--layer-height={layer_height}", f"--fill-density={infill:g}%",
        f"--filament-diameter={FILAMENT_DIAMETER}", f"--temperature={filament.nozzle_temp:g}",
        f"--support-material-threshold={90 - filament.max_overhang_angle:g}",
        f"--bed-shape=0x0,{x:g}x0,{x:g}x{y:g},0x{y:g}", f"--max-print-height={z:g}", f"--center={x / 2:g},{y / 2:g}",
    ]
    if infill >= 100:
        args.append("--fill-pattern=rectilinear")  # the default pattern can't be printed solid
    with tempfile.TemporaryDirectory() as d:
        stl = Path(d) / "part.stl"
        mesh.export(stl)
        plain = _run(exe, [*args, "--no-support-material"], stl, Path(d) / "a.gcode")
        full = _run(exe, [*args, "--support-material"], stl, Path(d) / "b.gcode")
    return {
        "filament_g": round(full["cm3"] * filament.density, 2),
        "support_g": round(max(0.0, full["cm3"] - plain["cm3"]) * filament.density, 2),
        "time_min": round(full["min"], 1) if config and full["min"] is not None else None,
        "infill_percent": infill,
        "settings": str(config) if config else "PrusaSlicer defaults",
    }
