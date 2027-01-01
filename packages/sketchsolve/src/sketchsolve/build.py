"""Turn a solved sketch into build123d geometry."""
from __future__ import annotations

import math

from build123d import Edge, Face, Line, Plane, Wire


def _edge(sketch, result, name):
    if name in sketch._lines:
        return Line(*(result.points[p] for p in sketch._lines[name])).edge()
    center, start, end = (result.points[p] for p in sketch._arcs[name])
    first = math.atan2(start[1] - center[1], start[0] - center[0])
    sweep = (math.atan2(end[1] - center[1], end[0] - center[0]) - first) % math.tau
    middle = first + sweep / 2
    radius = result.radii[name]
    return Edge.make_three_point_arc(
        start, (center[0] + radius * math.cos(middle), center[1] + radius * math.sin(middle)), end)


def _wire(sketch, result, loop):
    if isinstance(loop, str):
        x, y = result.points[sketch._circles[loop][0]]
        return Wire.make_circle(result.radii[loop], Plane(origin=(x, y, 0)))
    return Wire([_edge(sketch, result, name) for name in loop])


def face(sketch, result):
    if not sketch._outline:
        raise ValueError("no profile was given")
    outer = _wire(sketch, result, sketch._outline)
    return Face(outer, [_wire(sketch, result, hole) for hole in sketch._holes])
