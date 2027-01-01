"""Turn a solved sketch into build123d geometry."""
from __future__ import annotations

from build123d import Face, Line, Wire


def face(sketch, result):
    if not sketch._outline:
        raise ValueError("no profile was given")
    edges = [Line(*(result.points[p] for p in sketch._lines[name])) for name in sketch._outline]
    return Face(Wire(edges))
