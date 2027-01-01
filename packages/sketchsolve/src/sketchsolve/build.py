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


def is_open(sketch, points) -> bool:
    if isinstance(sketch._outline, str):
        return False
    ends = []
    for name in sketch._outline:
        edge = sketch._lines[name] if name in sketch._lines else sketch._arcs[name][1:]
        ends += [points[p] for p in edge]
    return any(sum(math.dist(p, q) < 1e-6 for q in ends) != 2 for p in ends)


def turns(sketch, points) -> bool:
    """True if the outline runs anticlockwise, walking its edges in the order given."""
    if isinstance(sketch._outline, str):
        return True
    ends = []
    for name in sketch._outline:
        if name in sketch._lines:
            a, b = (points[p] for p in sketch._lines[name])
            ends.append((a, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), b))
        else:
            center, a, b = (points[p] for p in sketch._arcs[name])
            radius = math.dist(center, a)
            first = math.atan2(a[1] - center[1], a[0] - center[0])
            middle = first + ((math.atan2(b[1] - center[1], b[0] - center[0]) - first) % math.tau) / 2
            ends.append((a, (center[0] + radius * math.cos(middle), center[1] + radius * math.sin(middle)), b))
    # Each edge is walked from whichever end is nearest to where the last one finished.
    path = list(ends[0])
    if len(ends) > 1 and min(math.dist(path[0], ends[1][0]), math.dist(path[0], ends[1][2])) < min(
            math.dist(path[-1], ends[1][0]), math.dist(path[-1], ends[1][2])):
        path.reverse()
    for a, middle, b in ends[1:]:
        path += [middle, b] if math.dist(path[-1], a) <= math.dist(path[-1], b) else [middle, a]
    return sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(path, path[1:] + path[:1])) > 0


def face(sketch, result):
    if not sketch._outline:
        raise ValueError("no profile was given")
    outer = _wire(sketch, result, sketch._outline)
    return Face(outer, [_wire(sketch, result, hole) for hole in sketch._holes])
