"""Run PrusaSlicer as a separate program and hand back its G-code."""
from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from cadcore.profiles import load_filament, load_printer
from printcheck.slicer import FILAMENT_DIAMETER, find_slicer

PATTERNS = ("gyroid", "grid", "cubic", "honeycomb")


@dataclass(frozen=True)
class Settings:
    pattern: str
    density: int  # percent of infill
    walls: int    # perimeter lines


class Slicer(Protocol):
    def slice(self, mesh, settings: Settings) -> str:
        """The G-code for the mesh as it stands, +Z up."""


class PrusaSlicer:
    def __init__(self, printer, filament, layer_height: float = 0.2, config=None):
        self.printer, self.filament = load_printer(printer), load_filament(filament)
        self.layer_height, self.config = layer_height, config
        if config and not Path(config).is_file():
            raise ValueError(f"no slicer settings file at {config}")

    def arguments(self, mesh, settings: Settings) -> list[str]:
        """The part stays where the mesh has it. Your own settings file is left to say everything it says."""
        (x0, y0, _), (x1, y1, _) = mesh.bounds
        tuned = [f"--fill-pattern={settings.pattern}", f"--fill-density={settings.density}%",
                 f"--perimeters={settings.walls}", "--support-material", f"--center={(x0 + x1) / 2:g},{(y0 + y1) / 2:g}"]
        if self.config:
            return ["--load", str(self.config), *tuned]
        x, y, z = self.printer.build_volume
        f = self.filament
        return [f"--nozzle-diameter={self.printer.nozzle_diameter}", f"--layer-height={self.layer_height}",
                f"--filament-diameter={FILAMENT_DIAMETER}", f"--temperature={f.nozzle_temp:g}",
                f"--support-material-threshold={90 - f.max_overhang_angle:g}",
                f"--bed-shape=0x0,{x:g}x0,{x:g}x{y:g},0x{y:g}", f"--max-print-height={z:g}", *tuned]

    def slice(self, mesh, settings: Settings) -> str:
        args = [find_slicer(), "--export-gcode", *self.arguments(mesh, settings)]
        with tempfile.TemporaryDirectory() as d:
            stl, out = Path(d) / "part.stl", Path(d) / "part.gcode"
            mesh.export(stl)
            done = subprocess.run([*args, "-o", str(out), str(stl)], capture_output=True, text=True, timeout=600)
            if done.returncode or not out.exists():
                tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["no message"]
                raise RuntimeError(f"PrusaSlicer failed: {tail[0]}")
            return out.read_text(errors="replace")
