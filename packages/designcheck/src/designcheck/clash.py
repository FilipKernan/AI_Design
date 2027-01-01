"""Clashes between parts across joint motion. Lengths are mm, angles degrees.

The joint advances by `spare gap / reach`, which is the furthest it can turn before any point could
close the gap, so nothing hides between two samples.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import trimesh

TOLERANCE = 0.01  # mm; a spare gap below this counts as a clash, which also bounds the step from below
FINE_STEP = 0.25  # degrees between samples inside a clash, to find where it ends


@dataclass(frozen=True)
class RotatingJoint:
    """Parts are given where they sit at 0 degrees, and so are `axis` and `origin`."""
    name: str
    parent: str
    child: str
    axis: tuple[float, float, float]
    limits: tuple[float, float]
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def transform(self, angle: float) -> np.ndarray:
        return trimesh.transformations.rotation_matrix(math.radians(angle), self.axis, self.origin)

    def reach(self, mesh: trimesh.Trimesh) -> float:
        """Distance from the axis to the farthest point of a part."""
        axis = np.asarray(self.axis, float) / np.linalg.norm(self.axis)
        return float(np.linalg.norm(np.cross(mesh.vertices - self.origin, axis), axis=1).max())


@dataclass(frozen=True)
class Clash:
    a: str
    b: str
    joint: str
    start: float
    end: float
    gap: float  # smallest gap seen, 0 when the parts overlap
    location: tuple[float, float, float]

    def __str__(self) -> str:
        where = ", ".join(f"{v:.1f}" for v in self.location)
        how = "overlapping" if self.gap == 0 else f"{self.gap:.2f} mm apart"
        return (f"{self.a} hits {self.b} from {self.start:.1f}° to {self.end:.1f}° of {self.joint}, "
                f"{how}, at ({where})")


@dataclass
class ClashReport:
    clashes: list[Clash]
    methods: dict[tuple[str, str], str]  # how each pair, named in sorted order, was checked

    @property
    def ok(self) -> bool:
        return not self.clashes

    def __str__(self) -> str:
        return "\n".join(map(str, self.clashes)) or "no clashes"


def _gap(fixed: trimesh.collision.CollisionManager, mesh, transform) -> tuple[float, np.ndarray]:
    distance, data = fixed.min_distance_single(mesh, transform=transform, return_data=True)
    points = list(data._points.values())
    return max(0.0, float(distance)), np.mean(points, axis=0)


def _sweep(a: str, fixed_mesh, b: str, moving, joint: RotatingJoint, gap: float) -> list[Clash]:
    fixed = trimesh.collision.CollisionManager()
    fixed.add_object(a, fixed_mesh)
    reach = joint.reach(moving)
    low, high = joint.limits
    angle, clashes, open_ = low, [], None
    while True:
        distance, point = _gap(fixed, moving, joint.transform(angle))
        spare = distance - gap
        if spare <= TOLERANCE:
            if open_ is None:
                open_ = [angle, angle, distance, point]
            open_[1] = angle
            if distance < open_[2]:
                open_[2:] = [distance, point]
        elif open_ is not None:
            clashes.append(open_)
            open_ = None
        if angle >= high:
            break
        safe = FINE_STEP if spare <= TOLERANCE or reach == 0 else math.degrees(spare / reach)
        angle = min(high, angle + safe)
    if open_ is not None:
        clashes.append(open_)
    return [Clash(a, b, joint.name, s, e, d, tuple(float(v) for v in p)) for s, e, d, p in clashes]


def check_clashes(parts: dict, joints: list[RotatingJoint], gap: float = 1.0) -> ClashReport:
    """parts maps a name to a mesh. Separate parts must stay at least `gap` apart."""
    for j in joints:
        for name in (j.parent, j.child):
            if name not in parts:
                raise ValueError(f"joint {j.name!r} names an unknown part {name!r}")
    clashes, methods = [], {}
    for j in joints:
        pair = tuple(sorted((j.parent, j.child)))
        methods[pair] = "conservative"
        clashes += _sweep(j.parent, parts[j.parent], j.child, parts[j.child], j, gap)
    return ClashReport(clashes, methods)
