"""2D sketches defined by constraints, solved by PlaneGCS (FreeCAD's solver). Lengths are mm, angles degrees.

    s = Sketch()
    s.point("a", 0, 0, fixed=True)    # positions are only a rough first guess
    s.point("b", 37, 2)
    s.line("bottom", "a", "b")
    s.horizontal("bottom")
    s.distance("a", "b", "width")     # a number, or the name of a parameter
    s.solve(width=40)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from planegcs import Sketch as _Gcs

RESIDUAL = 1e-6  # largest constraint error accepted as solved


@dataclass
class SketchResult:
    dof: int                      # ways the sketch can still move
    loose: list[str]              # the points and curves that can move
    conflicts: list[str]          # constraints that can't all hold
    points: dict[str, tuple[float, float]]
    radii: dict[str, float]
    _sketch: "Sketch" = field(repr=False, default=None)

    @property
    def ok(self) -> bool:
        return not self.conflicts and self.dof == 0

    def __str__(self) -> str:
        lines = []
        if self.conflicts:
            lines.append("these constraints can't all hold: " + ", ".join(self.conflicts))
        elif self.dof:
            lines.append(f"{', '.join(self.loose)} can still move; {self.dof} more "
                         f"{'dimension is' if self.dof == 1 else 'dimensions are'} needed")
        return "\n".join(lines) or "solved"

    def face(self):
        """The profile as a build123d face."""
        if not self.ok:
            raise ValueError(str(self))
        from .build import face

        return face(self._sketch, self)


class Sketch:
    def __init__(self):
        self._points: dict[str, tuple[float, float, bool]] = {}
        self._lines: dict[str, tuple[str, str]] = {}
        self._constraints: list[tuple[str, str, tuple, object]] = []  # name, kind, entities, value
        self._outline: list[str] = []

    # Geometry
    def point(self, name: str, x: float, y: float, fixed: bool = False) -> None:
        self._new(name)
        self._points[name] = (float(x), float(y), fixed)

    def line(self, name: str, start: str, end: str) -> None:
        self._new(name)
        self._need(self._points, start, end)
        self._lines[name] = (start, end)

    def profile(self, edges: list[str]) -> None:
        """The closed outline to turn into a face, edge by edge."""
        self._need(self._lines, *edges)
        self._outline = list(edges)

    # Constraints
    def horizontal(self, line: str, name: str | None = None) -> None:
        self._need(self._lines, line)
        self._add(name, "horizontal", (line,))

    def vertical(self, line: str, name: str | None = None) -> None:
        self._need(self._lines, line)
        self._add(name, "vertical", (line,))

    def distance(self, a: str, b: str, value: float | str, name: str | None = None) -> None:
        self._need(self._points, a, b)
        self._add(name, "distance", (a, b), value)

    def _new(self, name: str) -> None:
        if name in self._points or name in self._lines:
            raise ValueError(f"{name!r} is already defined")

    def _need(self, table: dict, *names: str) -> None:
        for n in names:
            if n not in table:
                raise ValueError(f"unknown name {n!r}")

    def _add(self, name, kind, entities, value=None) -> None:
        name = name or f"{kind}({', '.join(entities)})"
        if any(c[0] == name for c in self._constraints):
            raise ValueError(f"constraint {name!r} is already defined")
        self._constraints.append((name, kind, entities, value))

    # Solving
    def solve(self, **params: float) -> SketchResult:
        values = {}
        for name, _, _, value in self._constraints:
            if isinstance(value, str):
                if value not in params:
                    raise ValueError(f"no value given for parameter {value!r}")
                value = params[value]
            values[name] = value
        gcs, points, tags = self._build(values)
        gcs.solve()
        diagnosis = gcs.diagnose()
        conflicts = {tags[t] for t in diagnosis.conflicting if t in tags}
        conflicts |= {name for tag, name in tags.items() if abs(gcs.constraint_error(tag)) > RESIDUAL}
        loose = [] if conflicts or not diagnosis.dof else self._loose(values, diagnosis.dof)
        return SketchResult(diagnosis.dof, loose, [c[0] for c in self._constraints if c[0] in conflicts],
                            {n: gcs.get_point(p) for n, p in points.items()}, {}, self)

    def _build(self, values: dict):
        gcs = _Gcs()
        points, lines, tags = {}, {}, {}
        for name, (x, y, fixed) in self._points.items():
            points[name] = gcs.add_fixed_point(x, y) if fixed else gcs.add_point(x, y)
        for name, (a, b) in self._lines.items():
            lines[name] = gcs.add_line(points[a], points[b])
        for name, kind, on, _ in self._constraints:
            if kind == "horizontal":
                tag = gcs.horizontal(lines[on[0]])
            elif kind == "vertical":
                tag = gcs.vertical(lines[on[0]])
            else:
                tag = gcs.set_p2p_distance(points[on[0]], points[on[1]], float(values[name]))
            tags[tag] = name
        return gcs, points, tags

    def _loose(self, values: dict, dof: int) -> list[str]:
        """Pin each coordinate in turn: if that removes a degree of freedom, it was free."""
        loose = []
        for name in self._points:
            for axis in (0, 1):
                gcs, points, _ = self._build(values)
                gcs.solve()
                pin = gcs.coordinate_x if axis == 0 else gcs.coordinate_y
                pin(points[name], gcs.add_fixed_param(gcs.get_point(points[name])[axis]))
                if gcs.diagnose().dof < dof:
                    loose.append(name)
                    break
        return loose
