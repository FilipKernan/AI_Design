"""(body + keep_in) - keep_out - cutters, as one watertight mesh. Lengths are mm.

Cutters go last, so holes and bearing seats stay the size they were drawn.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import trimesh
from cadcore.mesh import sealed
from cadcore.report import Diagnostic, Report, Verdict, run_checks

ANGLE = 0.1  # radians between neighbouring facets of a curved shape, at most


def _mesh(what: str, shape, tol: float) -> trimesh.Trimesh:
    if isinstance(shape, trimesh.Trimesh):
        return sealed(shape)
    if not hasattr(shape, "tessellate"):
        raise TypeError(f"{what}: give a trimesh mesh or a build123d shape, not a {type(shape).__name__}")
    vertices, faces = shape.tessellate(tol, ANGLE)
    return sealed(trimesh.Trimesh([tuple(v) for v in vertices], faces))


@dataclass(frozen=True)
class Recipe:
    name: str
    body: object           # the organic shape
    keep_in: tuple = ()    # pads around bolts and bearings, always solid
    keep_out: tuple = ()   # space for motors, wires and tools, always empty
    cutters: tuple = ()    # exact holes and seats, cut last
    tol: float = 0.01      # mm, the largest gap between a true curve and its mesh

    def __post_init__(self):
        if not (isinstance(self.name, str) and self.name.isidentifier()):
            raise ValueError(f"{self.name!r} can't be a name; use letters, digits and underscores")
        if not (math.isfinite(self.tol) and self.tol > 0):
            raise ValueError(f"tol is {self.tol}; give a number above 0")
        object.__setattr__(self, "body", _mesh("body", self.body, self.tol))
        for field in ("keep_in", "keep_out", "cutters"):
            object.__setattr__(self, field, tuple(_mesh(field, s, self.tol) for s in getattr(self, field)))

    @property
    def inputs(self):
        yield "body", self.body
        for field in ("keep_in", "keep_out", "cutters"):
            for i, mesh in enumerate(getattr(self, field)):
                yield f"{field}[{i}]", mesh


@dataclass(frozen=True)
class Result:
    report: Report
    mesh: trimesh.Trimesh | None  # only when the report passes


class _Check:
    name, method = "", "measured"

    def fail(self, code, message, source, fix, **values) -> Diagnostic:
        return Diagnostic(code, Verdict.FAIL, message, method=self.method, source=source, fix=fix, **values)


class InputCheck(_Check):
    name = "inputs"

    def __init__(self, recipe):
        self.recipe = recipe

    def run(self):
        return [self.fail("H001", f"{what} is open or inside out", what, "close its holes and point its faces outwards")
                for what, mesh in self.recipe.inputs if not mesh.is_volume]


class ConflictCheck(_Check):
    name = "pads and spaces"

    def __init__(self, recipe):
        self.recipe = recipe

    def run(self):
        found = []
        for i, pad in enumerate(self.recipe.keep_in):
            for j, space in enumerate(self.recipe.keep_out):
                shared = _boolean("intersection", [pad, space])
                if not shared.is_empty and shared.volume > 1e-3:
                    found.append(self.fail("H002", f"keep_in[{i}] and keep_out[{j}] overlap: it can't be both solid "
                                           "and empty", f"keep_in[{i}]", "move or shrink one of them",
                                           value=round(float(shared.volume), 3), unit="mm3"))
        return found


class OnePieceCheck(_Check):
    name = "one piece"

    def __init__(self, mesh):
        self.mesh = mesh

    def run(self):
        if self.mesh.is_empty:
            return [self.fail("H003", "nothing is left", "result", "check what keep_out and cutters remove")]
        pieces = [m for m in self.mesh.split(only_watertight=False) if m.volume > 0]  # cavities wind inwards
        if len(pieces) != 1:
            return [self.fail("H004", f"the result is in {len(pieces)} pieces", "result",
                              "join them with the body or a pad", value=len(pieces), limit=1)]
        if not self.mesh.is_volume:
            return [self.fail("H005", "the result isn't watertight", "result", "move surfaces that only just touch")]
        return []


def _boolean(kind: str, meshes: list) -> trimesh.Trimesh:
    return getattr(trimesh.boolean, kind)(meshes, engine="manifold") if len(meshes) > 1 else meshes[0].copy()


def build(recipe: Recipe) -> Result:
    checks = run_checks(recipe.name, [InputCheck(recipe)])
    if not checks.ok:
        return Result(checks, None)
    mesh = _boolean("union", [recipe.body, *recipe.keep_in])
    mesh = _boolean("difference", [mesh, *recipe.keep_out, *recipe.cutters])
    report = run_checks(recipe.name, [InputCheck(recipe), ConflictCheck(recipe), OnePieceCheck(mesh)])
    return Result(report, mesh if report.ok else None)
