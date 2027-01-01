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
STEPS = (8, 32)  # when one jump from the last good shape fails, walk there in this many steps


@dataclass
class SketchResult:
    dof: int                      # ways the sketch can still move
    loose: list[str]              # the points and curves that can move
    conflicts: list[str]          # constraints that can't all hold
    points: dict[str, tuple[float, float]]
    radii: dict[str, float]
    problem: str = ""             # solved, but not into a usable shape
    _sketch: "Sketch" = field(repr=False, default=None)

    @property
    def ok(self) -> bool:
        return not self.conflicts and self.dof == 0 and not self.problem

    def __str__(self) -> str:
        lines = []
        if self.conflicts:
            lines.append("these constraints can't all hold: " + ", ".join(self.conflicts))
        elif self.dof:
            lines.append(f"{', '.join(self.loose)} can still move; {self.dof} more "
                         f"{'dimension is' if self.dof == 1 else 'dimensions are'} needed")
        elif self.problem:
            lines.append(self.problem)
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
        self._circles: dict[str, tuple[str, float]] = {}   # centre, rough radius
        self._arcs: dict[str, tuple[str, str, str]] = {}   # centre, start, end; anticlockwise
        self._constraints: list[tuple[str, str, tuple, object]] = []  # name, kind, entities, value
        self._outline: list[str] = []
        self._holes: list[str | list[str]] = []
        self._last = None  # (values, solved result) of the last good solve

    # Geometry
    def point(self, name: str, x: float, y: float, fixed: bool = False) -> None:
        self._new(name)
        self._points[name] = (float(x), float(y), fixed)

    def line(self, name: str, start: str, end: str) -> None:
        self._new(name)
        self._need(self._points, start, end)
        self._lines[name] = (start, end)

    def circle(self, name: str, center: str, radius: float) -> None:
        """radius is a first guess; use radius() to set it."""
        self._new(name)
        self._need(self._points, center)
        self._circles[name] = (center, float(radius))

    def arc(self, name: str, center: str, start: str, end: str) -> None:
        """An arc running anticlockwise from start to end."""
        self._new(name)
        self._need(self._points, center, start, end)
        self._arcs[name] = (center, start, end)

    def profile(self, edges: list[str], holes: list = ()) -> None:
        """The closed outline to turn into a face. A hole is a circle's name or its own list of edges."""
        for loop in (edges, *holes):
            if isinstance(loop, str):
                self._need(self._circles, loop)
            else:
                for edge in loop:
                    self._need(self._lines if edge in self._lines else self._arcs, edge)
        self._outline, self._holes = list(edges), list(holes)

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

    def offset(self, a: str, b: str, dx: float | str | None = None, dy: float | str | None = None,
               name: str | None = None) -> None:
        """b's position minus a's, along X and Y. Unlike distance, this has a direction, so it can't flip."""
        self._need(self._points, a, b)
        for axis, value in (("x", dx), ("y", dy)):
            if value is not None:
                self._add(name and f"{name} {axis}", f"offset_{axis}", (a, b), value)

    def line_distance(self, point: str, line: str, value: float | str, name: str | None = None) -> None:
        self._need(self._points, point)
        self._need(self._lines, line)
        self._add(name, "line_distance", (point, line), value)

    def radius(self, curve: str, value: float | str, name: str | None = None) -> None:
        self._curve(curve)
        self._add(name, "radius", (curve,), value)

    def angle(self, a: str, b: str, degrees: float | str, name: str | None = None) -> None:
        """Anticlockwise angle from line a's direction to line b's."""
        self._need(self._lines, a, b)
        self._add(name, "angle", (a, b), degrees)

    def parallel(self, a: str, b: str, name: str | None = None) -> None:
        self._need(self._lines, a, b)
        self._add(name, "parallel", (a, b))

    def perpendicular(self, a: str, b: str, name: str | None = None) -> None:
        self._need(self._lines, a, b)
        self._add(name, "perpendicular", (a, b))

    def tangent(self, a: str, b: str, name: str | None = None) -> None:
        """A line and a curve, or two curves."""
        for entity in (a, b):
            if entity not in self._lines:
                self._curve(entity)
        if a in self._lines and b in self._lines:
            raise ValueError("two lines can't be tangent")
        self._add(name, "tangent", (a, b) if a in self._lines or b not in self._lines else (b, a))

    def equal(self, a: str, b: str, name: str | None = None) -> None:
        """Two lines of equal length, or two curves of equal radius."""
        if a in self._lines:
            self._need(self._lines, b)
        else:
            self._curve(a), self._curve(b)
        self._add(name, "equal", (a, b))

    def coincident(self, a: str, b: str, name: str | None = None) -> None:
        self._need(self._points, a, b)
        self._add(name, "coincident", (a, b))

    def point_on(self, point: str, target: str, name: str | None = None) -> None:
        self._need(self._points, point)
        if target not in self._lines:
            self._curve(target)
        self._add(name, "point_on", (point, target))

    def symmetric(self, a: str, b: str, middle: str, name: str | None = None) -> None:
        """middle sits halfway between a and b."""
        self._need(self._points, a, b, middle)
        self._add(name, "symmetric", (a, b, middle))

    def _curve(self, name: str) -> None:
        self._need(self._circles if name in self._circles else self._arcs, name)

    def _new(self, name: str) -> None:
        if any(name in t for t in (self._points, self._lines, self._circles, self._arcs)):
            raise ValueError(f"{name!r} is already defined")
        self._last = None

    def _need(self, table: dict, *names: str) -> None:
        for n in names:
            if n not in table:
                raise ValueError(f"unknown name {n!r}")

    def _add(self, name, kind, entities, value=None) -> None:
        name = name or f"{kind}({', '.join(entities)})"
        if any(c[0] == name for c in self._constraints):
            raise ValueError(f"constraint {name!r} is already defined")
        self._constraints.append((name, kind, entities, value))
        self._last = None

    # Solving
    def solve(self, **params: float) -> SketchResult:
        values = {}
        for name, _, _, value in self._constraints:
            if isinstance(value, str):
                if value not in params:
                    raise ValueError(f"no value given for parameter {value!r}")
                value = params[value]
            values[name] = value
        result = self._attempt(values, self._last and self._last[1])
        if not result.ok and not result.dof and self._last:
            result = next((r for n in STEPS if (r := self._walk(values, n)).ok), result)
        if result.ok:
            self._last = values, result
        return result

    def _walk(self, target: dict, steps: int) -> SketchResult:
        """Move the dimensions a little at a time, each solve starting from the one before."""
        start, shape = self._last
        for i in range(1, steps + 1):
            values = {n: v if v is None else start[n] + (v - start[n]) * i / steps for n, v in target.items()}
            shape = self._attempt(values, shape)
            if not shape.ok:
                break
        return shape

    def _attempt(self, values: dict, start: SketchResult | None) -> SketchResult:
        """One solve, beginning from `start`, or from the rough sketch."""
        gcs, ids, tags = self._build(values, start)
        gcs.solve()
        diagnosis = gcs.diagnose()
        conflicts = {tags[t] for t in diagnosis.conflicting if t in tags}
        conflicts |= {name for tag, name in tags.items() if abs(gcs.constraint_error(tag)) > RESIDUAL}
        loose = [] if conflicts or not diagnosis.dof else self._loose(values, start, diagnosis.dof)
        radii = {n: gcs.get_circle(ids[n]).radius for n in self._circles}
        radii |= {n: gcs.get_arc(ids[n]).radius for n in self._arcs}
        result = SketchResult(diagnosis.dof, loose, [c[0] for c in self._constraints if c[0] in conflicts],
                              {n: gcs.get_point(ids[n]) for n in self._points}, radii, _sketch=self)
        if result.ok and self._outline:
            result.problem = self._check_shape(result)
        return result

    def _check_shape(self, result: SketchResult) -> str:
        from .build import face, turns

        drawn = {n: (x, y) for n, (x, y, _) in self._points.items()}
        if turns(self, result.points) != turns(self, drawn):
            return "the sketch flipped: the outline now runs the other way round from the rough sketch"
        try:
            valid = face(self, result).is_valid
        except Exception:  # OpenCascade raises several unrelated types for a shape it can't build
            valid = False
        return "" if valid else "the outline or a hole crosses itself or another, or a hole is outside"

    def _build(self, values: dict, start: SketchResult | None = None):
        """A fresh solver with everything in it, the ids of each entity, and each constraint's tag."""
        gcs = _Gcs()
        ids, tags = {}, {}
        points = {n: start.points[n] if start else (x, y) for n, (x, y, _) in self._points.items()}
        for name, (_, _, fixed) in self._points.items():
            x, y = points[name]
            ids[name] = gcs.add_fixed_point(x, y) if fixed else gcs.add_point(x, y)
        for name, (a, b) in self._lines.items():
            ids[name] = gcs.add_line(ids[a], ids[b])
        for name, (center, radius) in self._circles.items():
            ids[name] = gcs.add_circle(ids[center], gcs.add_param(start.radii[name] if start else radius))
        for name, (center, begin, end) in self._arcs.items():
            (cx, cy), (sx, sy), (ex, ey) = (points[p] for p in (center, begin, end))
            first = math.atan2(sy - cy, sx - cx)
            sweep = (math.atan2(ey - cy, ex - cx) - first) % math.tau
            ids[name] = gcs.add_arc_cse(ids[center], ids[begin], ids[end], math.hypot(sx - cx, sy - cy),
                                        first, first + sweep)
        for name, kind, on, _ in self._constraints:
            tags[self._constrain(gcs, ids, kind, on, values.get(name))] = name
        return gcs, ids, tags

    def _constrain(self, gcs, ids, kind, on, value):
        at = [ids[n] for n in on]
        shape = ["line" if n in self._lines else "circle" if n in self._circles else "arc" if n in self._arcs
                 else "point" for n in on]
        if kind in ("horizontal", "vertical", "parallel", "perpendicular", "coincident"):
            return getattr(gcs, kind)(*at)
        if kind == "distance":
            return gcs.set_p2p_distance(*at, float(value))
        if kind.startswith("offset"):
            axis = 0 if kind.endswith("x") else 1
            a, b = (gcs.get_point_param_ids(p)[axis] for p in at)
            return gcs.difference(a, b, gcs.add_fixed_param(float(value)))
        if kind == "line_distance":
            return gcs.set_p2l_distance(*at, float(value))
        if kind == "angle":
            return gcs.set_l2l_angle(*at, math.radians(value))
        if kind == "radius":
            return (gcs.set_circle_radius if shape[0] == "circle" else gcs.set_arc_radius)(at[0], float(value))
        if kind == "tangent":
            joint = set(self._ends(on[0])) & set(self._ends(on[1]))
            if joint:  # tangent where they meet: the direct form, which stays well-conditioned
                point = ids[min(joint)]
                now = gcs.calculate_angle_via_point(*at, point)
                return gcs.set_angle_via_point(*at, point, math.pi * round(now / math.pi))
            if shape == ["arc", "circle"]:
                at, shape = at[::-1], shape[::-1]
            return getattr(gcs, f"tangent_{shape[0]}_{shape[1]}")(*at)
        if kind == "equal":
            if shape[0] == "line":
                return gcs.equal_length(*at)
            if shape == ["arc", "circle"]:
                at, shape = at[::-1], shape[::-1]
            return getattr(gcs, f"equal_radius_{shape[0][0]}{shape[1][0]}")(*at)
        if kind == "point_on":
            return getattr(gcs, f"point_on_{shape[1]}")(*at)
        return gcs.symmetric_point(*at)

    def _ends(self, name: str) -> tuple:
        """The named points where a line or arc begins and ends."""
        if name in self._lines:
            return self._lines[name]
        return self._arcs[name][1:] if name in self._arcs else ()

    def _loose(self, values: dict, start: SketchResult | None, dof: int) -> list[str]:
        """Pin each coordinate and radius in turn: if that removes a degree of freedom, it was free."""
        def frees(pin) -> bool:
            gcs, ids, _ = self._build(values, start)
            gcs.solve()
            pin(gcs, ids)
            return gcs.diagnose().dof < dof

        def coordinate(name, axis):
            def pin(gcs, ids):
                now = gcs.add_fixed_param(gcs.get_point(ids[name])[axis])
                (gcs.coordinate_x if axis == 0 else gcs.coordinate_y)(ids[name], now)
            return pin

        loose = [n for n in self._points if frees(coordinate(n, 0)) or frees(coordinate(n, 1))]
        loose += [n for n in self._circles if frees(lambda g, i, n=n: g.set_circle_radius(i[n], g.get_circle(i[n]).radius))]
        loose += [n for n in self._arcs if frees(lambda g, i, n=n: g.set_arc_radius(i[n], g.get_arc(i[n]).radius))]
        return loose
