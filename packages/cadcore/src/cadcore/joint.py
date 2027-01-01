"""The one definition of a joint, read by fits, clash checks and (later) robot export."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class RotatingJoint:
    """Parts are given where they sit at 0 degrees, and so are `axis` and `origin`."""
    name: str
    parent: str
    child: str
    axis: tuple[float, float, float]
    limits: tuple[float, float]  # degrees
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0)  # mm, midway between the bearings
    play: float = 0.0             # mm, looseness of the shaft across its diameter, from a fit coupon
    bearing_spacing: float = 0.0  # mm between the two supports

    def __post_init__(self):
        numbers = (*self.axis, *self.limits, *self.origin, self.play, self.bearing_spacing)
        if not all(math.isfinite(v) for v in numbers):
            raise ValueError(f"joint {self.name!r} has a number that isn't finite")
        if not np.linalg.norm(self.axis):
            raise ValueError(f"joint {self.name!r} needs an axis with a direction")
        if self.limits[0] > self.limits[1]:
            raise ValueError(f"joint {self.name!r} has limits {self.limits}; give the lower one first")
        if self.play < 0:
            raise ValueError(f"joint {self.name!r}: play can't be negative")
        if self.play and self.bearing_spacing <= 0:
            raise ValueError(f"joint {self.name!r} has play, so it needs a bearing_spacing")

    def wobble(self, reach: float) -> float:
        return self.play * reach / self.bearing_spacing if self.play else 0.0

    def transform(self, angle: float) -> np.ndarray:
        """4 x 4 matrix that turns a part by `angle` degrees."""
        x, y, z = np.asarray(self.axis, float) / np.linalg.norm(self.axis)
        cross = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
        turn = math.radians(angle)
        out = np.eye(4)
        out[:3, :3] += math.sin(turn) * cross + (1 - math.cos(turn)) * cross @ cross
        out[:3, 3] = np.asarray(self.origin, float) - out[:3, :3] @ self.origin
        return out

    def reach(self, points) -> float:
        """Distance from the axis to the farthest of the points."""
        axis = np.asarray(self.axis, float) / np.linalg.norm(self.axis)
        return float(np.linalg.norm(np.cross(np.asarray(points, float) - self.origin, axis), axis=1).max())

    def extent(self, points) -> float:
        """Distance from the origin to the farthest of the points."""
        return float(np.linalg.norm(np.asarray(points, float) - self.origin, axis=1).max())


@dataclass(frozen=True)
class Closure:
    """A hinge that closes a loop, which a tree of joints can't hold."""
    name: str
    link_a: str
    link_b: str
    origin: tuple[float, float, float]  # mm
    axis: tuple[float, float, float]
    limits: tuple[float, float] = (-180.0, 180.0)  # degrees

    def __post_init__(self):
        if not (isinstance(self.name, str) and self.name.isidentifier()):
            raise ValueError(f"{self.name!r} can't be a name; use letters, digits and underscores")
        numbers = (*self.origin, *self.axis, *self.limits)
        if not all(map(math.isfinite, numbers)) or not np.linalg.norm(self.axis):
            raise ValueError(f"closure {self.name!r} needs finite numbers and an axis with a direction")
        if self.limits[0] > self.limits[1]:
            raise ValueError(f"closure {self.name!r} has limits {self.limits}; give the lower one first")
        if self.link_a == self.link_b:
            raise ValueError(f"closure {self.name!r} joins {self.link_a!r} to itself")
