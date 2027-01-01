"""Find a light shape for a box-shaped space from its loads. Lengths are mm, forces N, stiffness MPa.

The space is cut into cubes, and pyMOTO decides how much material each one holds so the part bends as little
as possible for its volume. An overhang filter keeps what is left printable in the chosen direction.
The optimizer's own numbers are not proof: check the shape with stress analysis and printcheck.
"""
from __future__ import annotations

import contextlib
import io
import math
import warnings
from dataclasses import dataclass

import numpy as np
import pymoto as pym
import trimesh
from cadcore.profiles import load_filament
from cadcore.report import Diagnostic, Report, Severity, Verdict, run_checks
from scipy import ndimage
from scipy.sparse import SparseEfficiencyWarning
from skimage.measure import marching_cubes

UP = tuple(sign + axis for sign in "+-" for axis in "xyz")
MAX_DIRECT = 12_000  # cells; past this only the multigrid solver is quick enough, and it needs even sides
MAX_CELLS = 40_000
SHARPEN = (1, 2, 4, 8, 16)  # each stage pushes part-full cells harder towards full or empty
EMPTY = 1e-6        # stiffness of an empty cell beside a full one, which keeps the equations solvable
PENALTY = 3         # makes half-full cells poor value
SOLID = 0.5         # a cell at least this full is part of the shape
GREY = 0.2          # more than this share of part-full cells means it hasn't settled
EPS = 1e-6


@dataclass(frozen=True)
class Region:
    """A box from one corner to the other. It may be flat, to pick a face or an edge."""
    low: tuple[float, float, float]
    high: tuple[float, float, float]

    def __post_init__(self):
        low, high = (tuple(float(v) for v in c) for c in (self.low, self.high))
        if len(low) != 3 or len(high) != 3 or not all(a <= b and math.isfinite(a) and math.isfinite(b)
                                                      for a, b in zip(low, high)):
            raise ValueError(f"a region goes from a low corner to a high corner, not {self.low} to {self.high}")
        object.__setattr__(self, "low", low)
        object.__setattr__(self, "high", high)

    def holds(self, points: np.ndarray) -> np.ndarray:
        """Which of the points, an (..., 3) array, are inside or on the box."""
        return ((points >= np.array(self.low) - EPS) & (points <= np.array(self.high) + EPS)).all(axis=-1)


@dataclass(frozen=True)
class Load:
    where: Region
    force: tuple[float, float, float]  # N, shared between the grid points in the region
    case: str = "main"                 # loads with another case name act at another time

    def __post_init__(self):
        force = tuple(float(v) for v in self.force)
        if len(force) != 3 or not all(map(math.isfinite, force)) or not any(force):
            raise ValueError(f"a load needs a force that isn't zero, not {self.force}")
        object.__setattr__(self, "force", force)


@dataclass(frozen=True)
class Study:
    name: str
    size: tuple[float, float, float]  # the largest space the part may fill, from (0, 0, 0)
    cell: float                       # mm, the smallest detail
    fixed: tuple[Region, ...]         # where the part is held
    loads: tuple[Load, ...]
    e_mpa: float                      # stiffness of the printed material
    filament: str
    fraction: float = 0.3             # of the space to fill
    keep_in: tuple[Region, ...] = ()  # always solid
    keep_out: tuple[Region, ...] = ()  # always empty
    up: str = "+z"                    # print direction
    overhang_limit: bool = True
    iterations: int = 60

    def __post_init__(self):
        for field in ("fixed", "loads", "keep_in", "keep_out"):
            object.__setattr__(self, field, tuple(getattr(self, field)))
        if not (isinstance(self.name, str) and self.name.isidentifier()):
            raise ValueError(f"{self.name!r} can't be a name; use letters, digits and underscores")
        for what in ("cell", "e_mpa"):
            value = getattr(self, what)
            if not (math.isfinite(value) and value > 0):
                raise ValueError(f"{what} is {value}; give a number above 0")
        if not 0 < self.fraction < 1:
            raise ValueError(f"fraction is {self.fraction}; give a share of the space between 0 and 1")
        if self.up not in UP:
            raise ValueError(f"up is {self.up!r}; give one of {', '.join(UP)}")
        if self.iterations < 1:
            raise ValueError("iterations must be at least 1")
        if len(self.size) != 3 or not all(math.isfinite(v) and v > 0 for v in self.size):
            raise ValueError(f"size is {self.size}; give three lengths above 0")
        if any(abs(v / self.cell - round(v / self.cell)) > EPS or round(v / self.cell) < 1 for v in self.size):
            raise ValueError(f"each side of {self.size} must be a whole number of {self.cell} mm cells")
        if (count := math.prod(self.shape)) > MAX_CELLS:
            raise ValueError(f"that is {count} cells and the limit is {MAX_CELLS}; use a larger cell")
        if count > MAX_DIRECT and any(n % 2 for n in self.shape):
            raise ValueError(f"{self.shape} cells: above {MAX_DIRECT}, every side needs an even number of cells")
        load_filament(self.filament)
        if not self.fixed:
            raise ValueError("say where the part is held: fixed is empty")
        if not self.loads:
            raise ValueError("give at least one load")
        nodes, cells = self.nodes, self.cells
        held = np.zeros(nodes.shape[:3], bool)
        for where, what in [(r, "fixed") for r in self.fixed] + [(load.where, "load") for load in self.loads]:
            if not where.holds(nodes).any():
                raise ValueError(f"the {what} region {where.low} to {where.high} holds no point of the grid")
        for where in self.fixed:
            held |= where.holds(nodes)
        points = nodes[held]
        if np.linalg.matrix_rank(points - points.mean(axis=0), tol=EPS) < 2:
            raise ValueError("the part is held at one point or along one line, so it can spin; fix three points "
                             "that aren't in a line")
        for r in (*self.keep_in, *self.keep_out):
            if not r.holds(cells).any():
                raise ValueError(f"the keep_in or keep_out region {r.low} to {r.high} holds no cell centre; give it "
                                 "some thickness")
        empty = self.marked(self.keep_out)
        if (empty & self.marked(self.keep_in)).any():
            raise ValueError("keep_in and keep_out overlap: it can't be both solid and empty")
        for load in self.loads:
            if not (~held & load.where.holds(nodes)).any():
                raise ValueError("a load sits only on fixed points, so it does nothing")
            if not (self.beside(load.where) & ~empty).any():
                raise ValueError("a load is inside keep_out, where there can be no material")
        for case in sorted({load.case for load in self.loads}):
            total = np.zeros(nodes.shape)
            for load in self.loads:
                if load.case == case:
                    hit = load.where.holds(nodes) & ~held
                    total[hit] += np.array(load.force) / hit.sum()
            if np.abs(total).max() <= EPS * max(max(map(abs, load.force)) for load in self.loads):
                raise ValueError(f"the loads in case {case!r} cancel each other, so nothing pushes")
        if (share := self.pads().mean()) > self.fraction:
            raise ValueError(f"fraction is {self.fraction}, but the pads and the cells under the loads already fill "
                             f"{share:.0%}; raise fraction or shrink keep_in")

    @property
    def shape(self) -> tuple[int, int, int]:
        return tuple(round(v / self.cell) for v in self.size)

    @property
    def nodes(self) -> np.ndarray:
        """Grid point positions, (nx+1, ny+1, nz+1, 3)."""
        return np.moveaxis(np.indices([n + 1 for n in self.shape]), 0, -1) * self.cell

    @property
    def cells(self) -> np.ndarray:
        """Cell centre positions, (nx, ny, nz, 3)."""
        return (np.moveaxis(np.indices(self.shape), 0, -1) + 0.5) * self.cell

    def marked(self, regions) -> np.ndarray:
        """Which cells have their centre in any of the regions."""
        out = np.zeros(self.shape, bool)
        for r in regions:
            out |= r.holds(self.cells)
        return out

    def pads(self) -> np.ndarray:
        """The cells that are always solid: keep_in, and one under each load so it has something to push on."""
        out = self.marked(self.keep_in)
        for load in self.loads:
            out |= self.beside(load.where) & ~self.marked(self.keep_out)
        return out

    def beside(self, region: Region) -> np.ndarray:
        """Which cells have a corner in the region."""
        inside = region.holds(self.nodes)
        out = np.zeros(self.shape, bool)
        for i, j, k in np.ndindex(2, 2, 2):
            nx, ny, nz = self.shape
            out |= inside[i:i + nx, j:j + ny, k:k + nz]
        return out


@dataclass(frozen=True)
class Result:
    report: Report
    mesh: trimesh.Trimesh | None  # only when the report passes
    density: np.ndarray           # (nx, ny, nz), how full each cell is


class _Pin(pym.Module):
    """Force the pads solid and the spaces empty."""

    def __init__(self, solid: np.ndarray, empty: np.ndarray):
        self.solid, self.empty = solid, empty

    def __call__(self, x):
        return np.where(self.empty, 0.0, np.where(self.solid, 1.0, x))

    def _sensitivity(self, dy):
        return np.where(self.empty | self.solid, 0.0, dy)


class _Sharpen(pym.Module):
    """A soft step at half full, steeper as beta grows."""

    def __init__(self):
        self.beta = SHARPEN[0]

    def __call__(self, x):
        edge = math.tanh(self.beta / 2)
        return (edge + np.tanh(self.beta * (x - 0.5))) / (2 * edge)

    def _sensitivity(self, dy):
        slope = 1 - np.tanh(self.beta * (self.sig_in[0].state - 0.5)) ** 2
        return dy * self.beta * slope / (2 * math.tanh(self.beta / 2))


class _Stiffness(pym.Module):
    """Part-full cells are penalised, so the answer tends to full or empty."""

    def __call__(self, x):
        return EMPTY + (1 - EMPTY) * x ** PENALTY

    def _sensitivity(self, dy):
        return dy * (1 - EMPTY) * PENALTY * self.sig_in[0].state ** (PENALTY - 1)


class _Problem:
    """The finite element side of a study."""

    def __init__(self, study: Study):
        self.study = study
        nx, ny, nz = study.shape
        self.domain = pym.VoxelDomain(nx, ny, nz, study.cell, study.cell, study.cell)
        self.order = self.domain.elements  # cell index to element number
        nodes = self.domain.nodes
        fixed = np.zeros(study.nodes.shape[:3], bool)
        for r in study.fixed:
            fixed |= r.holds(study.nodes)
        self.fixed_dofs = self.domain.get_dofnumber(nodes[fixed], np.arange(3), ndof=3).ravel()
        cases = sorted({load.case for load in study.loads})
        self.force = np.zeros((self.domain.nnodes * 3, len(cases)))
        for load in study.loads:
            hit = nodes[load.where.holds(study.nodes) & ~fixed]
            for axis, value in enumerate(load.force):
                self.force[self.domain.get_dofnumber(hit, axis, ndof=3).ravel(), cases.index(load.case)] += value / len(hit)

    def flat(self, grid: np.ndarray) -> np.ndarray:
        out = np.empty(self.domain.nel, grid.dtype)
        out[self.order.ravel()] = grid.ravel()
        return out

    def grid(self, flat: np.ndarray) -> np.ndarray:
        return flat[self.order]

    def bending(self, density: pym.Signal) -> pym.Signal:
        """The work the loads do, N mm: less is stiffer. Build inside a pym.Network."""
        stiffness = _Stiffness()(density)
        matrix = pym.AssembleStiffness(self.domain, bc=self.fixed_dofs, e_modulus=self.study.e_mpa,
                                       poisson_ratio=0.35)(stiffness)
        solver = None  # pyMOTO picks a direct one
        if not any(n % 2 for n in self.study.shape):
            solver = pym.solvers.CG(preconditioner=pym.solvers.GeometricMultigrid(self.domain), tol=1e-6)
        moved = pym.LinSolve(solver=solver)(matrix, self.force)
        return pym.EinSum("ij,ij->")(moved, self.force)


def compliance(study: Study, density: np.ndarray) -> float:
    """The work the loads do on a shape, N mm: less is stiffer."""
    problem = _Problem(study)
    with pym.Network():
        out = problem.bending(pym.Signal("x", state=problem.flat(np.asarray(density, float))))
    return float(out.state)


def unsupported(solid: np.ndarray, up: str, angle: float) -> int:
    """Solid cells with nothing under them within `angle` degrees of straight down. The bed holds the first layer."""
    axis = "xyz".index(up[1])
    layers = np.moveaxis(solid, axis, 0)[::1 if up[0] == "+" else -1]
    reach = math.tan(math.radians(angle)) + EPS
    wide = int(reach)
    near = np.array([[math.hypot(a, b) <= reach for b in range(-wide, wide + 1)] for a in range(-wide, wide + 1)])
    return sum(int((above & ~ndimage.binary_dilation(below, structure=near)).sum())
               for below, above in zip(layers[:-1], layers[1:]))


def _solve(study: Study) -> np.ndarray:
    problem = _Problem(study)
    pads = study.pads()
    pin = lambda: _Pin(problem.flat(pads), problem.flat(study.marked(study.keep_out)))
    with pym.Network() as network:
        design = pym.Signal("x", state=np.full(problem.domain.nel, float(study.fraction)))
        sharpen = _Sharpen()
        shape = pin()(sharpen(pym.DensityFilter(problem.domain, radius=1.5)(design)))
        if study.overhang_limit:
            angle = load_filament(study.filament).max_overhang_angle
            shape = pin()(pym.OverhangFilter(problem.domain, direction=study.up, overhang_angle=angle)(shape))
        bending = problem.bending(shape)
        start = float(bending.state)
        if not math.isfinite(start):
            raise ValueError("the part can move where it is held, so the loads can't be solved")
        goal = pym.MathExpression(f"100 * inp0 / {start!r}")(bending)
        used = pym.EinSum("i->")(shape)
        excess = pym.MathExpression(f"10 * (inp0 / {study.fraction * problem.domain.nel!r} - 1)")(used)
    for stage, beta in enumerate(SHARPEN):
        sharpen.beta = beta
        left = (study.iterations + stage) // len(SHARPEN)  # the stages add up to `iterations`
        if left:
            pym.minimize_mma(design, [goal, excess], network, maxit=left, move=0.2, verbosity=0)
    network.response()
    return problem.grid(np.clip(shape.state, 0, 1))


def _mesh(density: np.ndarray, cell: float) -> trimesh.Trimesh:
    padded = np.pad(density, 1)
    vertices, faces, _, _ = marching_cubes(padded, SOLID)
    mesh = trimesh.Trimesh((vertices - 0.5) * cell, faces)
    if mesh.volume < 0:
        mesh.invert()
    return mesh


class _Check:
    name, method = "", "measured"

    def __init__(self, study: Study, density: np.ndarray):
        self.study, self.density, self.solid = study, density, density >= SOLID

    def found(self, code, message, fix, verdict=Verdict.FAIL, severity=Severity.ERROR, **values) -> Diagnostic:
        return Diagnostic(code, verdict, message, severity, method=self.method, source=self.study.name, fix=fix, **values)


class JoinedCheck(_Check):
    name = "one piece"

    def run(self):
        labels, count = ndimage.label(self.solid)
        held = set(labels[self._beside(self.study.fixed)]) - {0}
        loaded = [set(labels[self._beside([load.where])]) - {0} for load in self.study.loads]
        if not held or any(not (pieces & held) for pieces in loaded):
            return [self.found("T001", "a load has no solid path to where the part is held",
                               "raise fraction, check keep_out, or run more iterations")]
        if count != 1:
            return [self.found("T002", f"the shape is in {count} pieces", "raise fraction or run more iterations",
                               value=count, limit=1)]
        return []

    def _beside(self, regions):
        return np.logical_or.reduce([self.study.beside(r) for r in regions])


class OverhangCheck(_Check):
    name = "overhang"

    def run(self):
        angle = load_filament(self.study.filament).max_overhang_angle
        if not (count := unsupported(self.solid, self.study.up, angle)):
            return []
        return [self.found("T003", f"{count} cells have nothing under them within {angle:g}° and may need support",
                           "check it with printcheck, or try another print direction", Verdict.PASS, Severity.WARNING,
                           value=count)]


class SettledCheck(_Check):
    name = "settled"

    def run(self):
        grey = float(((self.density > 0.1) & (self.density < 0.9)).mean())
        if grey <= GREY:
            return []
        return [self.found("T004", "many cells are still part-full, so the shape hasn't settled",
                           "run more iterations", Verdict.PASS, Severity.WARNING, value=round(grey, 3), limit=GREY)]


def optimize(study: Study) -> Result:
    with contextlib.redirect_stdout(io.StringIO()), warnings.catch_warnings():  # pyMOTO prints as it goes,
        warnings.simplefilter("ignore", SparseEfficiencyWarning)               # which would spoil JSON output
        density = _solve(study)
    checks = [JoinedCheck(study, density), OverhangCheck(study, density), SettledCheck(study, density)]
    report = run_checks(study.name, checks)
    return Result(report, _mesh(density, study.cell) if report.ok else None, density)
