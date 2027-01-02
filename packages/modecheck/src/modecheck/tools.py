"""Run Gmsh (GPL-2.0+) and CalculiX (GPL-2.0+) as separate programs. Neither is ever imported.

Units are mm, tonnes and seconds, so stiffness is in MPa and frequencies in Hz.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

TIMEOUT = 600  # seconds for one program


def _program(name: str, variable: str) -> str:
    found = os.environ.get(variable) or shutil.which(name)
    if not found:
        raise RuntimeError(f"{name} not found; install it or set {variable} to the program")
    return found


def _run(args: list[str], folder: Path) -> str:
    done = subprocess.run(args, cwd=folder, capture_output=True, text=True, timeout=TIMEOUT)
    if done.returncode:
        said = (done.stdout + done.stderr).strip().splitlines()
        tail = [line for line in said if "error" in line.lower()][:3] or said[-3:]
        raise RuntimeError(f"{Path(args[0]).name} failed: {' '.join(tail) or done.returncode}")
    return done.stdout


def _write_part(part, folder: Path) -> str:
    """A file Gmsh can mesh, from a STEP file, a mesh file, a trimesh or a build123d shape."""
    if hasattr(part, "wrapped"):  # a build123d shape
        from build123d import export_step

        export_step(part, str(folder / "part.step"))
        return "part.step"
    if isinstance(part, (str, os.PathLike)):
        path = Path(part)
        if not path.is_file():
            raise RuntimeError(f"no part file at {path}")
        if path.suffix.lower() in (".step", ".stp"):
            shutil.copy(path, folder / "part.step")
            return "part.step"
        import trimesh

        part = trimesh.load(path, force="mesh")
    if not part.is_watertight:
        raise RuntimeError("the part is not watertight, so it has no inside to mesh")
    part.export(folder / "part.stl")
    (folder / "part.geo").write_text('Merge "part.stl";\nClassifySurfaces{40*Pi/180, 1, 1, Pi};\n'
                                     "CreateGeometry;\nSurface Loop(1) = Surface{:};\nVolume(1) = {1};\n"
                                     # Bent edges can turn an element inside out, and a mesh file is faceted anyway.
                                     "Mesh.SecondOrderLinear = 1;\n")
    return "part.geo"


def read_msh(text: str) -> tuple[np.ndarray, np.ndarray]:
    """Points and 10-point tetrahedra, as rows of point numbers, from Gmsh's format 2.2."""
    lines = text.splitlines()
    first = lines.index("$Nodes") + 2
    rows = [line.split() for line in lines[first:first + int(lines[first - 1])]]
    number = {int(r[0]): i for i, r in enumerate(rows)}
    points = np.array([r[1:4] for r in rows], float)
    first = lines.index("$Elements") + 2
    tets = []
    for line in lines[first:first + int(lines[first - 1])]:
        row = [int(v) for v in line.split()]
        if row[1] == 11:  # a 10-point tetrahedron
            nodes = [number[n] for n in row[3 + row[2]:]]
            nodes[8], nodes[9] = nodes[9], nodes[8]  # Gmsh and CalculiX order the last two edges differently
            tets.append(nodes)
    if not tets:
        raise RuntimeError("Gmsh made no solid elements; check that the part is one closed solid")
    return points, np.array(tets)


def mesh(part, size: float) -> tuple[np.ndarray, np.ndarray]:
    gmsh = _program("gmsh", "MODECHECK_GMSH")
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        source = _write_part(part, folder)
        _run([gmsh, source, "-3", "-order", "2", "-clmax", f"{size:g}", "-clmin", f"{size:g}", "-format", "msh2",
              "-o", "part.msh"], folder)
        return read_msh((folder / "part.msh").read_text())


def _rows(values, per_line: int = 8) -> str:
    return "\n".join(",".join(map(str, values[i:i + per_line])) for i in range(0, len(values), per_line))


def deck(points, tets, held: np.ndarray, densities: np.ndarray, modulus: float, poisson: float, modes: int) -> str:
    """A CalculiX frequency analysis. `held` are the fixed points; `densities` is one per element, t/mm3."""
    out = ["*NODE, NSET=ALL"]
    out += [f"{i + 1},{x:.9g},{y:.9g},{z:.9g}" for i, (x, y, z) in enumerate(points)]
    for k, density in enumerate(np.unique(densities)):
        out.append(f"*ELEMENT, TYPE=C3D10, ELSET=E{k}")
        out += [",".join(map(str, [e + 1, *(tets[e] + 1)])) for e in np.flatnonzero(densities == density)]
        out += [f"*MATERIAL, NAME=M{k}", "*ELASTIC", f"{modulus:g},{poisson:g}", "*DENSITY", f"{density:.9g}",
                f"*SOLID SECTION, ELSET=E{k}, MATERIAL=M{k}"]
    out += ["*NSET, NSET=HELD", _rows([int(i) + 1 for i in held]), "*BOUNDARY", "HELD,1,3",
            "*STEP", "*FREQUENCY", str(modes), "*END STEP"]
    return "\n".join(out) + "\n"


def read_frequencies(text: str) -> list[float]:
    """Hz, lowest first, from CalculiX's .dat file."""
    found, reading = [], False
    for line in text.splitlines():
        squeezed = line.replace(" ", "")
        if squeezed == "EIGENVALUEOUTPUT":
            reading = True
        elif reading and squeezed.startswith("PARTICIPATION"):
            break
        elif reading and len(row := line.split()) == 5 and row[0].isdigit():
            found.append(float(row[3]))
    if not found:
        raise RuntimeError("CalculiX gave no frequencies")
    return found


def solve(text: str) -> list[float]:
    ccx = _program("ccx", "MODECHECK_CCX")
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        (folder / "job.inp").write_text(text)
        _run([ccx, "-i", "job"], folder)
        result = folder / "job.dat"
        return read_frequencies(result.read_text() if result.exists() else "")
