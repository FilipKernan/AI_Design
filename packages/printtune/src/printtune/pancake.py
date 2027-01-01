"""Run PancakeSlicer's engine as a separate program: flat slices, and slices with curved top layers.

It is AGPL-3.0 and runs in its own container with no network. The image is pinned to the one tested.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from cadcore.profiles import load_filament, load_printer

from .slicer import Settings

IMAGE = "ghcr.io/zimengxiong/pancakeslicer@sha256:6908b52b274282f8dc02c6f6328c68b226ab2d2965c51268a4423ba3b679e37d"
ENGINE = "/app/engine/nonplanar_slice_tool"
PRINTER = "Bambu Lab P1P 0.4 nozzle"  # the one printer supported: profile bambu_p1p
FILAMENTS = {"PLA": "Generic PLA", "PETG": "Generic PETG", "ABS": "Generic ABS", "ASA": "Generic ASA",
             "TPU": "Generic TPU"}
PROCESS = "0.20mm Standard"
WORK = "/work"  # where the container sees the files: a Windows path isn't one it can mount to


@dataclass(frozen=True)
class Tops:
    gcode: str
    rms_mm: float | None  # how far the printed top is from the shape's
    curved_mm2: float     # top area that got curved layers
    hits: int             # moves where the head would strike the part
    unreachable: bool     # the slicer left a curved top out because the head can't get there
    checked: bool         # the head clearance check ran
    seconds: float | None = None


class PancakeSlicer:
    def __init__(self, printer, filament, command: str | None = None):
        """`command` runs the engine; the default is Docker, or PRINTTUNE_PANCAKE if set."""
        self.printer, self.filament = load_printer(printer), load_filament(filament)
        if self.printer != load_printer("bambu_p1p"):
            raise ValueError("curved layers are only supported on the Bambu P1P")
        if self.filament.name.upper() not in FILAMENTS:
            raise ValueError(f"no PancakeSlicer filament for {self.filament.name}")
        self.command = command or os.environ.get("PRINTTUNE_PANCAKE")

    def _engine(self, folder: Path) -> list[str]:
        if self.command:
            return [*shlex.split(self.command)]
        user = ["--user", f"{os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") else []
        return ["docker", "run", "--rm", "--network", "none", *user, "-v", f"{folder}:{WORK}", "--entrypoint", ENGINE,
                IMAGE]

    def available(self) -> bool:
        if self.command:
            return shutil.which(shlex.split(self.command)[0]) is not None
        return bool(shutil.which("docker")) and subprocess.run(["docker", "image", "inspect", IMAGE],
                                                              capture_output=True).returncode == 0

    def slice(self, mesh, settings: Settings) -> str:
        return self.tops(mesh, settings, False).gcode

    def tops(self, mesh, settings: Settings, curved: bool) -> Tops:
        if not self.available():
            raise RuntimeError(f"PancakeSlicer not found. Run: docker pull {IMAGE}")
        (x0, y0, _), (x1, y1, _) = mesh.bounds
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d).resolve()
            stl, out, report = folder / "part.stl", folder / "part.gcode", folder / "part.json"
            mesh.export(stl)
            inside = lambda path: str(path) if self.command else f"{WORK}/{path.name}"
            args = ["--catalog", "/app/engine/resources/catalog", "--profiles", "/app/engine/resources/profiles",
                    "--printer", PRINTER, "--process", PROCESS,
                    "--filament", FILAMENTS[self.filament.name.upper()],
                    "--set", f"sparse_infill_density={settings.density}%",
                    "--set", f"sparse_infill_pattern={settings.pattern}", "--set", f"wall_loops={settings.walls}",
                    "--set", "enable_support=1",  # its profiles print overhangs in mid-air
                    "--set", f"support_threshold_angle={90 - self.filament.max_overhang_angle:g}",
                    "--center", f"{(x0 + x1) / 2:g},{(y0 + y1) / 2:g}", "--json", inside(report), "-o", inside(out)]
            args += ["--set", "nonplanar_mode=nonplanar_top", "--verify"] if curved else ["--force-planar"]
            done = subprocess.run([*self._engine(folder), *args, inside(stl)], capture_output=True, text=True, timeout=900)
            if done.returncode or not out.exists():
                tail = (done.stdout + done.stderr).strip().splitlines()[-1:] or ["no message"]
                raise RuntimeError(f"PancakeSlicer failed: {tail[0]}")
            totals = json.loads(report.read_text(encoding="utf-8"))["totals"]
            verifier = totals.get("verifier") or {}
            return Tops(out.read_text(errors="replace"), totals.get("whole_top_rms_mm"),
                        _footprint(done.stdout), (verifier.get("hit_moves") or 0) + (verifier.get("machine_hit_moves") or 0),
                        "curved_top_unreachable" in done.stdout, bool(verifier.get("ran")),
                        totals.get("estimated_time_s"))


def _footprint(text: str) -> float:
    for line in text.splitlines():
        if line.startswith("nonplanar_top_footprint_mm2 "):
            return float(line.split()[1])
    return 0.0
