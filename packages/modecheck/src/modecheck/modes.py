"""Natural frequencies of a part, and whether a motor would drive one of them.

The part is taken as solid, equally stiff every way, and held rigidly where you say. A printed part with
infill, loose screws or a soft mount rings elsewhere, so treat a pass as a first filter and confirm it
on the robot.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from cadcore.profiles import load_filament
from cadcore.report import Diagnostic, Report, Verdict, run_checks

from . import tools

# MPa, printed flat, from the maker's data sheet. PolyLite PETG data sheet V5.4: 2117.
MODULI = {"PETG": 2117.0}
POISSON = 0.38   # an assumed value for PETG; frequencies change little with it
MARGIN = 0.2     # a mode within this share of a driving frequency counts as resonance; a common rule of thumb
CONVERGED = 0.05  # the most a frequency may move on a finer mesh
REFINE = 1.5
FINER = 1.5  # the fine mesh needs at least this many times the elements to say anything
MOST_MODES = 60


def _positive(owner: str, **values: float) -> None:
    for name, value in values.items():
        if not (value > 0 and math.isfinite(value)):
            raise ValueError(f"{owner}: {name} must be greater than 0, got {value}")


@dataclass(frozen=True)
class Box:
    """From one corner to the other, mm. Make it a little larger than the face it picks."""
    low: tuple[float, float, float]
    high: tuple[float, float, float]

    def __post_init__(self):
        low, high = (tuple(float(v) for v in c) for c in (self.low, self.high))
        if len(low) != 3 or len(high) != 3 or not all(a <= b and math.isfinite(a + b) for a, b in zip(low, high)):
            raise ValueError(f"a box goes from a low corner to a high corner, not {self.low} to {self.high}")
        object.__setattr__(self, "low", low)
        object.__setattr__(self, "high", high)

    def holds(self, points: np.ndarray) -> np.ndarray:
        return ((points >= np.array(self.low)) & (points <= np.array(self.high))).all(axis=-1)


@dataclass(frozen=True)
class Mass:
    """Something bolted on, such as a motor: its weight spread over the part's material inside a box."""
    grams: float
    where: Box

    def __post_init__(self):
        _positive("mass", grams=self.grams)


@dataclass(frozen=True)
class Motor:
    name: str
    rpm: float
    harmonics: tuple[int, ...] = (1, 2)  # multiples of the turning speed that shake the part

    def __post_init__(self):
        object.__setattr__(self, "harmonics", tuple(self.harmonics))
        _positive(self.name, rpm=self.rpm)
        if not self.harmonics or any(h < 1 or h != int(h) for h in self.harmonics):
            raise ValueError(f"{self.name}: harmonics are whole numbers of 1 or more")


@dataclass(frozen=True, eq=False)
class Study:
    name: str
    part: object              # a STEP or mesh file, a trimesh or a build123d shape
    held: list                # boxes around the faces that are bolted down
    motors: list = ()
    masses: list = ()
    size: float = 3.0         # element size, mm
    margin: float = MARGIN
    modes: int = 6
    filament: str = "petg"
    modulus: float | None = None  # MPa; needed for a filament with no verified value here
    poisson: float = POISSON

    def __post_init__(self):
        if not self.name.replace("-", "").replace("_", "").isalnum():
            raise ValueError(f"{self.name!r} can't be a study name; use letters, digits, - and _")
        if not self.held:
            raise ValueError(f"{self.name}: say where the part is held, or it has nothing to ring against")
        for field, kind in (("held", Box), ("motors", Motor), ("masses", Mass)):
            if not all(isinstance(item, kind) for item in getattr(self, field)):
                raise ValueError(f"{self.name}: `{field}` takes {kind.__name__} objects")
        _positive(self.name, size=self.size)
        if not (0 <= self.margin < 1 and self.modes >= 1 and 0 <= self.poisson < 0.5):
            raise ValueError(f"{self.name}: margin is 0 to 1, modes 1 or more and poisson 0 to 0.5")
        material = load_filament(self.filament)
        if self.modulus is None and material.name.upper() not in MODULI:
            raise ValueError(f"{self.name}: no verified stiffness for {material.name}; give `modulus` in MPa")
        _positive(self.name, modulus=self.stiffness)

    @property
    def stiffness(self) -> float:
        return self.modulus if self.modulus is not None else MODULI[load_filament(self.filament).name.upper()]

    @property
    def density(self) -> float:
        return load_filament(self.filament).density * 1e-9  # g/cm3 to t/mm3

    @property
    def driven(self) -> list[tuple[str, float]]:
        """Every frequency a motor shakes the part at, Hz."""
        return [(m.name, m.rpm * h / 60) for m in self.motors for h in m.harmonics]


class Solver:
    """Frequencies from Gmsh and CalculiX."""

    def frequencies(self, study: Study, size: float, modes: int) -> tuple[list[float], int]:
        """Hz, and how many elements they were solved with."""
        points, tets = tools.mesh(study.part, size)
        smallest = float(np.ptp(points, axis=0).min())
        if study.size > smallest:  # elements bigger than the part is thick can't follow how it bends
            points, tets = tools.mesh(study.part, size * smallest / study.size)
        held = np.flatnonzero(np.any([box.holds(points) for box in study.held], axis=0))
        spread = points[held] - points[held].mean(axis=0) if len(held) else np.zeros((1, 3))
        if np.linalg.matrix_rank(spread, tol=1e-6) < 2:
            raise ValueError("the held boxes catch too little of the part to stop it turning; make them cover a face")
        corners = points[tets[:, :4]]
        volumes = np.abs(np.linalg.det(corners[:, 1:] - corners[:, :1])) / 6
        densities = np.full(len(tets), study.density)
        centres = corners.mean(axis=1)
        for mass in study.masses:
            inside = mass.where.holds(centres)
            if not inside.any():
                raise ValueError(f"the {mass.grams:g} g mass box holds none of the part")
            densities[inside] += mass.grams * 1e-6 / volumes[inside].sum()
        used = np.unique(tets)
        renumber = np.full(len(points), -1)
        renumber[used] = np.arange(len(used))
        return tools.solve(tools.deck(points[used], renumber[tets], renumber[np.intersect1d(held, used)], densities,
                                      study.stiffness, study.poisson, modes)), len(tets)


@dataclass(frozen=True)
class Result:
    frequencies: tuple[float, ...]  # Hz, from the finer mesh
    report: Report


class _Check:
    method = "static"

    def __init__(self, study, coarse=(), fine=(), elements=(0, 0)):
        self.study, self.coarse, self.fine, self.elements = study, coarse, fine, elements

    def found(self, code, verdict, message, fix, **values) -> Diagnostic:
        return Diagnostic(code, verdict, message, method=self.method, source=self.study.name, fix=fix, **values)


def _top(study: Study) -> float:
    """The highest frequency a mode could have and still matter."""
    return max((hz for _, hz in study.driven), default=0.0) * (1 + study.margin)


class MeshCheck(_Check):
    name = "mesh fine enough"

    def run(self):
        few, many = self.elements
        if many < FINER * few:
            return [self.found("V002", Verdict.UNKNOWN, f"the finer mesh has {many} elements against {few}, too "
                               "alike to show the answer has settled", "make `size` smaller", value=many,
                               limit=FINER * few)]
        moved = [abs(c - f) / f for c, f in zip(self.coarse, self.fine)]
        if not moved or max(moved) <= CONVERGED:
            return []
        return [self.found("V002", Verdict.UNKNOWN, f"a frequency still moves {max(moved):.0%} on a finer mesh",
                           "make `size` smaller", value=round(max(moved), 3), limit=CONVERGED, unit="share")]


class ModesCheck(_Check):
    name = "enough modes"

    def run(self):
        top = _top(self.study)
        if self.fine[-1] >= top:
            return []
        return [self.found("V003", Verdict.UNKNOWN, f"{len(self.fine)} modes only reach {self.fine[-1]:.4g} Hz, and "
                           f"the motors reach {top:.4g} Hz with the margin", "lower the fastest harmonic, or stiffen "
                           "the part so its modes are further apart", value=self.fine[-1], limit=top, unit="Hz")]


class ResonanceCheck(_Check):
    name = "resonance"

    def run(self):
        if not self.study.motors:
            return [self.found("V005", Verdict.UNKNOWN, "no motor was given, so there is nothing to check the modes "
                               "against", "add a Motor with its speed")]
        first = ", ".join(f"{f:.4g}" for f in self.fine[:4])
        self.name = f"resonance: modes at {first} Hz"  # the name is all a pass carries
        out = []
        for motor, hz in self.study.driven:
            for i, mode in enumerate(self.fine):
                if abs(mode - hz) <= self.study.margin * hz:
                    out.append(self.found("V001", Verdict.FAIL, f"{motor} shakes at {hz:g} Hz, close to mode "
                                          f"{i + 1} at {mode:.4g} Hz", "stiffen or lighten the part to move the mode, "
                                          "run the motor at another speed, or mount it softly", value=mode,
                                          limit=hz, unit="Hz"))
        return out


class _Failed(_Check):
    name = "solve"

    def __init__(self, study, error):
        super().__init__(study)
        self.error = error

    def run(self):
        return [self.found("V004", Verdict.UNKNOWN, f"couldn't find the frequencies: {self.error}",
                           "install Gmsh and CalculiX, or correct the part or box named")]


def analyze(study: Study, solver=None) -> Result:
    solver = solver or Solver()
    try:
        modes = study.modes
        while True:
            fine, many = solver.frequencies(study, study.size / REFINE, modes)
            if not fine or fine[-1] >= _top(study) or modes >= MOST_MODES or len(fine) < modes:
                break
            modes = min(modes * 2, MOST_MODES)
        coarse, few = solver.frequencies(study, study.size, modes)
        if not fine or not all(map(math.isfinite, [*fine, *coarse])):
            raise RuntimeError("the solver gave no usable frequencies")
    except Exception as e:  # whatever stopped it, nothing was decided
        return Result((), run_checks(study.name, [_Failed(study, e)]))
    checks = [kind(study, coarse, fine, (few, many)) for kind in (MeshCheck, ModesCheck, ResonanceCheck)]
    return Result(tuple(fine), run_checks(study.name, checks))
