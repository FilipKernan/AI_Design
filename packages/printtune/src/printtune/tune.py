"""Try ways to make and print a part, slice each, and keep the one that uses the least material.

There is no strength model yet, so the ranges you give are the strength limits: nothing below them is tried.
printcheck drops candidates that can't be printed before anything is sliced.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np
import optuna
import trimesh
from cadcore.profiles import load_filament, load_printer
from cadcore.report import Diagnostic, Report, Severity, Verdict, run_checks
from printcheck.check import check
from printcheck.geometry import bed_placement, clear_spot, orientations, to_mesh

from .gcode import Use, read
from .slicer import PATTERNS, Settings, Slicer

AXES = {"x": 0, "y": 1, "z": 2}
UPRIGHT = 0.5     # a load axis with more of it than this pointing up pulls layers apart (within 60° of vertical)
WAYS = 8          # ways up considered for one shape
DENSITY_STEP = 5
BETTER = 0.8      # curved tops must bring the top surface error below this share of the flat one
HEAVIER = 1.05    # and must not use more plastic than this times the flat one
AGREE = 0.02      # the G-code must add up to the slicer's own total this closely


@dataclass(frozen=True)
class Tune:
    name: str
    mesh: object = None                   # a fixed shape (mesh, build123d shape or file path), or:
    printer: str = "bambu_p1p"
    filament: str = "petg"
    part: object = None                   # a function of the parameters that returns the shape
    params: dict | None = None            # name: (low, high) for `part`
    accept: object = None                 # accept(mesh, params) -> bool, your own requirements
    densities: tuple[int, int] = (15, 40)
    walls: tuple[int, int] = (2, 4)
    patterns: tuple[str, ...] = PATTERNS
    load_axis: str | None = None          # the part's own axis along which the main load pulls
    trials: int = 60
    curved: bool = False                  # try curved top layers on the winner (P1P, PancakeSlicer)

    def __post_init__(self):
        if not (isinstance(self.name, str) and self.name.isidentifier()):
            raise ValueError(f"{self.name!r} can't be a name; use letters, digits and underscores")
        load_filament(self.filament)
        if self.curved and load_printer(self.printer) != load_printer("bambu_p1p"):
            raise ValueError("curved layers are only supported on the Bambu P1P; set curved=False")
        load_printer(self.printer)
        for name, values in (("densities", self.densities), ("walls", self.walls), ("trials", (self.trials,))):
            if not all(type(v) is int for v in values):
                raise ValueError(f"{name} must be whole numbers, not {getattr(self, name)}")
        object.__setattr__(self, "patterns", tuple(self.patterns))
        low, high = self.densities
        if not 0 < low <= high < 100:
            raise ValueError(f"densities are {self.densities}; give a low and a high percentage between 0 and 100")
        low, high = self.walls
        if not 1 <= low <= high:
            raise ValueError(f"walls are {self.walls}; give at least 1, low then high")
        if not self.patterns:
            raise ValueError("patterns is empty")
        if unknown := set(self.patterns) - set(PATTERNS):
            raise ValueError(f"unknown pattern {sorted(unknown)[0]!r}; choose from {', '.join(PATTERNS)}")
        if self.trials < 1:
            raise ValueError("trials must be at least 1")
        if self.load_axis not in (None, *AXES):
            raise ValueError(f"load_axis is {self.load_axis!r}; give x, y, z or None")
        if (self.mesh is None) == (self.part is None):
            raise ValueError("give either a mesh or a part function")
        for name, (a, b) in (self.params or {}).items():
            if not (math.isfinite(a) and math.isfinite(b) and a <= b):
                raise ValueError(f"parameter {name}: give a low then a high, not ({a}, {b})")


@dataclass(frozen=True)
class Top:
    curved: bool
    why: str


@dataclass(frozen=True)
class Candidate:
    settings: Settings
    params: dict
    matrix: np.ndarray          # from the part as drawn to how it is printed
    mesh: trimesh.Trimesh       # as printed, on the bed
    grams: float                # with support
    use: Use
    top: Top | None = None      # set when curved tops were tried
    gcode: str | None = None    # the file to print, when curved tops were tried


@dataclass(frozen=True)
class Result:
    report: Report
    best: Candidate | None  # only when the report passes or is unknown for a reason that leaves a candidate
    sliced: int = 0         # how many candidates the slicer was run on


class _Search:
    def __init__(self, study: Tune, slicer: Slicer):
        self.study, self.slicer = study, slicer
        self.printer, self.filament = load_printer(study.printer), load_filament(study.filament)
        self.shapes: dict = {}
        self.sliced: dict = {}
        self.failures: list[str] = []
        self.broken: dict = {}  # parameters whose shape couldn't be made: why
        self.open: set = set()  # parameters whose shape isn't watertight
        self.found: list[Candidate] = []

    def ways_up(self, params: dict) -> list:
        """(mesh on the bed, matrix) for each way up worth slicing: it fits, holds the load, and can be printed."""
        key = tuple(sorted(params.items()))
        if key not in self.shapes:
            s, p, f = self.study, self.printer, self.filament
            out = self.shapes[key] = []
            try:
                mesh = to_mesh(s.mesh if s.part is None else s.part(**params))
                wanted = s.accept is None or s.accept(mesh, params)
            except Exception as e:  # your own code: one bad set of values mustn't lose the others
                self.broken[key] = f"{type(e).__name__}: {e}"
                return out
            if not mesh.is_watertight:
                self.open.add(key)
                return out
            if wanted:
                for way in orientations(mesh, p.build_volume, p.excluded_areas, f.max_overhang_angle, 0.2,
                                        f.max_bridge, limit=WAYS):
                    if s.load_axis and abs(way.matrix[2, AXES[s.load_axis]]) > UPRIGHT:
                        continue
                    turned = mesh.copy()
                    turned.apply_transform(way.matrix)
                    fits, angle, _ = bed_placement(turned, p.build_volume, p.excluded_areas)
                    if not fits:
                        continue
                    spin = trimesh.transformations.rotation_matrix(math.radians(angle), (0, 0, 1))
                    turned.apply_transform(spin)
                    spot = clear_spot(*turned.extents[:2], p.build_volume, p.excluded_areas)
                    turned.apply_translation((*(np.array(spot) - turned.bounds[0, :2]), -turned.bounds[0, 2]))
                    if check(turned, p, f, orient=False).to_report().verdict != Verdict.FAIL:
                        out.append((turned, spin @ way.matrix))
                    if len(out) == WAYS:
                        break
        return self.shapes[key]

    def score(self, params: dict, way: int, settings: Settings) -> float:
        ways = self.ways_up(params)
        if not ways:
            raise optuna.TrialPruned()
        way %= len(ways)
        key = (tuple(sorted(params.items())), way, settings)
        if key not in self.sliced:
            mesh, matrix = ways[way]
            try:
                use = read(self.slicer.slice(mesh, settings))
                self.sliced[key] = Candidate(settings, params, matrix, mesh, use.claimed * self.filament.density, use)
                self.found.append(self.sliced[key])
            except (RuntimeError, ValueError) as e:
                self.failures.append(str(e))
                self.sliced[key] = None
        if self.sliced[key] is None:
            raise optuna.TrialPruned()
        return self.sliced[key].grams

    def trial(self, t: optuna.Trial) -> float:
        s = self.study
        params = {n: t.suggest_float(n, a, b) for n, (a, b) in (s.params or {}).items()}
        settings = Settings(t.suggest_categorical("pattern", list(s.patterns)),
                            t.suggest_int("density", *s.densities, step=self._step()), t.suggest_int("walls", *s.walls))
        return self.score(params, t.suggest_int("way", 0, WAYS - 1), settings)

    def _step(self) -> int:
        low, high = self.study.densities
        return DENSITY_STEP if (high - low) % DENSITY_STEP == 0 else 1

    def run(self) -> None:
        s = self.study
        optuna.logging.set_verbosity(optuna.logging.WARNING)
        study = optuna.create_study(sampler=optuna.samplers.TPESampler(seed=0))
        # Start from the leanest settings of each pattern each way up, so the obvious answers are never missed.
        ways = 1 if s.params else len(self.ways_up({}))  # a shape that changes needs the trials for its shape
        leanest = [{"pattern": p, "density": s.densities[0], "walls": s.walls[0], "way": w}
                   for w in range(ways) for p in s.patterns]
        for start in leanest[:s.trials]:
            study.enqueue_trial(start)
        study.optimize(self.trial, n_trials=s.trials)


def _support(use: Use) -> float:
    return sum(cm3 for label, cm3 in use.by_type.items() if label.startswith("Support"))


def _tops(study: Tune, slicer, best: Candidate, density: float) -> Candidate:
    """Slice the winner flat and curved, and use curved only where it is clearly better and safe."""
    flat, bent = (slicer.tops(best.mesh, best.settings, curved) for curved in (False, True))
    plain, use = read(flat.gcode), read(bent.gcode)
    measured = flat.rms_mm is not None and bent.rms_mm is not None
    errors = measured and f"top surface error {flat.rms_mm:.3f} mm flat, {bent.rms_mm:.3f} mm curved"
    if bent.hits:
        why = f"the head would hit the part on {bent.hits} moves"
    elif bent.unreachable:
        why = "the head can't reach a top that would need curving"
    elif _support(use) < 0.5 * _support(plain):
        why = "curved slicing leaves out the support this part needs"
    elif not bent.curved_mm2:
        why = "no top here is one to curve"
    elif not bent.checked:
        why = "the head clearance check didn't run, so the curved file isn't trusted"
    elif not measured:
        why = "the slicer didn't measure the top surface error"
    elif not bent.rms_mm < BETTER * flat.rms_mm:
        why = f"not enough better: {errors}"
    elif use.claimed > HEAVIER * plain.claimed:
        why = f"it takes more plastic: {use.claimed:.2f} cm3 against {plain.claimed:.2f}"
    else:
        minutes = f"; {flat.seconds / 60:.0f} min flat, {bent.seconds / 60:.0f} min curved" if flat.seconds else ""
        return replace(best, use=use, grams=use.claimed * density, gcode=bent.gcode,
                       top=Top(True, f"curved: {errors}{minutes}"))
    return replace(best, use=plain, grams=plain.claimed * density, gcode=flat.gcode, top=Top(False, why))


class TopsCheck:
    name, method = "curved tops", "measured"

    def __init__(self, study: Tune, best: Candidate | None):
        self.study, self.best = study, best

    def run(self):
        if not (self.best and self.best.top):
            return []
        top = self.best.top
        code, message, fix = (
            ("M007", f"curved top layers are experimental and the head model is an estimate ({top.why})",
             "check the G-code preview and stay with the print") if top.curved else
            ("M006", f"kept flat: {top.why}", "nothing to do; set curved=False to skip the attempt"))
        return [Diagnostic(code, Verdict.PASS, message, Severity.WARNING, method=self.method, source=self.study.name,
                           fix=fix)]


class _Check:
    name, method = "", "measured"

    def __init__(self, search: _Search, best: Candidate | None):
        self.search, self.best = search, best

    def found(self, code, verdict, message, fix, severity=Severity.ERROR, **values) -> Diagnostic:
        return Diagnostic(code, verdict, message, severity, method=self.method, source=self.search.study.name,
                          fix=fix, **values)


class AcceptableCheck(_Check):
    name = "something to print"

    def run(self):
        if self.best or self.search.failures or self.search.broken or self.search.open:
            return []
        return [self.found("M001", Verdict.FAIL, "no shape and way up in the ranges passes your requirements, "
                           "printcheck, the bed and the load direction", "widen the ranges or ease the requirement")]


class TotalsCheck(_Check):
    name = "plastic adds up"

    def run(self):
        if not self.best:
            return []
        use = self.best.use
        off = abs(use.total - use.claimed) / use.claimed if use.claimed else 1.0
        if off <= AGREE:
            return []
        return [self.found("M002", Verdict.UNKNOWN, f"the G-code adds up to {use.total:.2f} cm3 but the slicer says "
                           f"{use.claimed:.2f}", "check the slicer version and its settings file", value=round(off, 3),
                           limit=AGREE)]


class ShapeCheck(_Check):
    name = "shapes"

    def run(self):
        out = []
        # With a candidate to show, a set of values that failed is a warning and no more.
        severity = Severity.WARNING if self.best else Severity.ERROR
        if broken := self.search.broken:
            out.append(self.found("M004", Verdict.PASS if self.best else Verdict.UNKNOWN,
                                  f"the part couldn't be made for {len(broken)} sets of values: "
                                  f"{next(iter(broken.values()))}", "correct the part function or narrow params",
                                  severity))
        if self.search.open:
            out.append(self.found("M005", Verdict.PASS if self.best else Verdict.FAIL,
                                  f"the shape isn't watertight for {len(self.search.open)} sets of values",
                                  "close its holes", severity))
        return out


class SlicedCheck(_Check):
    name = "slicer"

    def run(self):
        if not (failures := self.search.failures):
            return []
        message = f"the slicer failed on {len(failures)} candidates: {failures[0]}"
        if self.best:
            return [self.found("M003", Verdict.PASS, message, "the others were scored; check those settings",
                               Severity.WARNING)]
        return [self.found("M003", Verdict.UNKNOWN, message, "install PrusaSlicer, or correct its settings file")]


def tune(study: Tune, slicer: Slicer) -> Result:
    search = _Search(study, slicer)
    search.run()
    best = min(search.found, key=lambda c: (c.grams, c.settings.walls, c.settings.density), default=None)
    if best and study.curved:
        try:
            best = _tops(study, slicer, best, search.filament.density)
        except (RuntimeError, ValueError, TypeError) as e:
            search.failures.append(str(e))
    checks = [AcceptableCheck(search, best), ShapeCheck(search, best), TotalsCheck(search, best),
              SlicedCheck(search, best), TopsCheck(study, best)]
    return Result(run_checks(study.name, checks), best, len(search.found))
