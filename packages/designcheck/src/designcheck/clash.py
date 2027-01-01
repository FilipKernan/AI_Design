"""Clashes between parts across joint motion. Lengths are mm, angles degrees.

The joint advances by `spare gap / reach`, which is the furthest it can turn before any point could
close the gap, so nothing hides between two samples. That holds for pairs with one joint between them.
Pairs with more are checked at random poses, which can miss a clash, and the report says so.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

import numpy as np
import trimesh

TOLERANCE = 0.01  # mm; a spare gap below this counts as a clash, which also bounds the step from below
FINE_STEP = 0.25  # degrees between samples inside a clash, to find where it ends
SAMPLES = 500     # random poses for a pair with two or more joints between it


@dataclass(frozen=True)
class RotatingJoint:
    """Parts are given where they sit at 0 degrees, and so are `axis` and `origin`."""
    name: str
    parent: str
    child: str
    axis: tuple[float, float, float]
    limits: tuple[float, float]
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0)
    play: float = 0.0             # looseness of the shaft across its diameter, from a fit coupon
    bearing_spacing: float = 0.0  # distance between the two supports

    def __post_init__(self):
        if self.play and self.bearing_spacing <= 0:
            raise ValueError(f"joint {self.name!r} has play, so it needs a bearing_spacing")

    def wobble(self, reach: float) -> float:
        return self.play * reach / self.bearing_spacing if self.play else 0.0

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
    gap: float  # smallest gap seen, 0 when the parts overlap
    location: tuple[float, float, float]
    joint: str | None = None      # with start and end: one joint moves, and this is the range that clashes
    start: float | None = None
    end: float | None = None
    pose: dict | None = None      # the worst sampled pose, when several joints move

    def __str__(self) -> str:
        when = ""
        if self.joint:
            when = f" from {self.start:.1f}° to {self.end:.1f}° of {self.joint}"
        elif self.pose:
            when = " at " + ", ".join(f"{n} {v:.1f}°" for n, v in self.pose.items()) + " (sampled)"
        how = "overlapping" if self.gap == 0 else f"{self.gap:.2f} mm apart"
        where = ", ".join(f"{v:.1f}" for v in self.location)
        return f"{self.a} hits {self.b}{when}, {how}, at ({where})"


@dataclass
class ClashReport:
    clashes: list[Clash]
    methods: dict[tuple[str, str], str]  # how each pair, named in sorted order, was checked

    @property
    def ok(self) -> bool:
        return not self.clashes

    def __str__(self) -> str:
        return "\n".join(map(str, self.clashes)) or "no clashes"


def _mesh(name: str, part) -> trimesh.Trimesh:
    """A trimesh as it is, or a build123d shape turned into one."""
    if not isinstance(part, trimesh.Trimesh):
        vertices, faces = part.tessellate(0.01, 0.1)
        part = trimesh.Trimesh([tuple(v) for v in vertices], faces)
    if not part.is_watertight:
        raise ValueError(f"part {name!r} is not watertight, so overlap can't be told apart from clearance")
    return part


def _chains(parts, joints) -> dict[str, list[RotatingJoint]]:
    """For each part, the joints that move it, from the fixed end outwards."""
    parent_of: dict[str, RotatingJoint] = {}
    for j in joints:
        for name in (j.parent, j.child):
            if name not in parts:
                raise ValueError(f"joint {j.name!r} names an unknown part {name!r}")
        if j.child in parent_of:
            raise ValueError(f"{j.child!r} hangs from two joints; a closed loop isn't supported yet")
        parent_of[j.child] = j
    chains = {}
    for name in parts:
        chain, at = [], name
        while at in parent_of:
            if parent_of[at] in chain:
                raise ValueError(f"joints form a closed loop at {at!r}, which isn't supported yet")
            chain.append(parent_of[at])
            at = parent_of[at].parent
        chains[name] = chain[::-1]
    return chains


def _pose(chain, angles) -> np.ndarray:
    out = np.eye(4)
    for j in chain:
        out = out @ j.transform(angles.get(j.name, 0.0))
    return out


class _Fixed:
    """The part that stays put, ready to be measured against."""

    def __init__(self, mesh: trimesh.Trimesh):
        self.mesh = mesh
        self.manager = trimesh.collision.CollisionManager()
        self.manager.add_object("fixed", mesh)

    def gap(self, moving: trimesh.Trimesh, transform) -> tuple[float, np.ndarray]:
        distance, data = self.manager.min_distance_single(moving, transform=transform, return_data=True)
        point = np.mean(list(data._points.values()), axis=0)
        if distance > 0:  # surfaces apart, but one part may sit wholly inside the other
            inside = trimesh.transform_points(moving.vertices[:1], transform)
            if self.mesh.contains(inside)[0]:
                return 0.0, inside[0]
            outside = trimesh.transform_points(self.mesh.vertices[:1], np.linalg.inv(transform))
            if moving.contains(outside)[0]:
                return 0.0, self.mesh.vertices[0]
        return max(0.0, float(distance)), point


def _point(p) -> tuple[float, float, float]:
    return tuple(float(v) for v in p)


def _sweep(a, fixed: _Fixed, b, moving, joint: RotatingJoint, need: float, reach: float) -> list[Clash]:
    low, high = joint.limits
    angle, spans, open_ = low, [], None
    while True:
        distance, point = fixed.gap(moving, joint.transform(angle))
        spare = distance - need
        if spare <= TOLERANCE:
            if open_ is None:
                open_ = [angle, angle, distance, point]
            open_[1] = angle
            if distance < open_[2]:
                open_[2:] = [distance, point]
        elif open_ is not None:
            spans.append(open_)
            open_ = None
        if angle >= high:
            break
        safe = FINE_STEP if spare <= TOLERANCE or reach == 0 else math.degrees(spare / reach)
        angle = min(high, angle + safe)
    if open_ is not None:
        spans.append(open_)
    return [Clash(a, b, d, _point(p), joint.name, s, e) for s, e, d, p in spans]


def _sample(a, fixed: _Fixed, b, moving, chain_a, chain_b, joints, need: float) -> list[Clash]:
    rng = np.random.default_rng(0)  # the same poses every run
    low, high = np.array([j.limits for j in joints], float).T
    poses = rng.uniform(low, high, (SAMPLES, len(joints)))
    corners = itertools.islice(itertools.product(*(j.limits for j in joints)), 64)
    worst = None
    for values in [np.zeros(len(joints)).clip(low, high), *corners, *poses]:
        angles = {j.name: float(v) for j, v in zip(joints, values)}
        from_a = np.linalg.inv(_pose(chain_a, angles))
        distance, point = fixed.gap(moving, from_a @ _pose(chain_b, angles))
        if distance - need <= TOLERANCE and (worst is None or distance < worst[0]):
            worst = distance, trimesh.transform_points([point], _pose(chain_a, angles))[0], angles
    return [] if worst is None else [Clash(a, b, worst[0], _point(worst[1]), pose=worst[2])]


def check_clashes(parts: dict, joints: list[RotatingJoint], gap: float = 1.0, print_error: float = 0.0,
                  touching: list = (), sliding: list = ()) -> ClashReport:
    """Check every pair of parts. parts maps a name to a trimesh mesh or a build123d shape.

    Separate parts must stay `gap + print_error` apart, plus the wobble of the joints between them.
    Pairs listed as touching or sliding are meant to be in contact, and are not checked.
    """
    chains = _chains(parts, joints)
    meshes = {name: _mesh(name, part) for name, part in parts.items()}
    marked = {}
    for mark, pairs in (("touching", touching), ("sliding", sliding)):
        for pair in pairs:
            unknown = set(pair) - set(parts)
            if unknown:
                raise ValueError(f"{mark} names an unknown part {unknown.pop()!r}")
            marked[tuple(sorted(pair))] = mark
    clashes, methods = [], {}
    for a, b in itertools.combinations(sorted(meshes), 2):
        if (a, b) in marked:
            methods[a, b] = marked[a, b]
            continue
        shared = [j for j in chains[a] if j in chains[b]]
        between = [j for j in chains[a] + chains[b] if j not in shared]
        # Keep the part with fewer joints still, so a single joint always moves b.
        x, y = (a, b) if len(chains[a]) <= len(chains[b]) else (b, a)
        reaches = [j.reach(meshes[y] if j in chains[y] else meshes[x]) for j in between]  # of the part each joint moves
        need = gap + print_error + sum(j.wobble(r) for j, r in zip(between, reaches))
        fixed = _Fixed(meshes[x])
        if not between:
            methods[a, b] = "static"
            distance, point = fixed.gap(meshes[y], np.eye(4))
            if distance - need <= TOLERANCE:
                clashes.append(Clash(x, y, distance, _point(point)))
        elif len(between) == 1:
            methods[a, b] = "conservative"
            clashes += _sweep(x, fixed, y, meshes[y], between[0], need, reaches[0])
        else:
            methods[a, b] = "sampled"
            clashes += _sample(x, fixed, y, meshes[y], chains[x], chains[y], between, need)
    return ClashReport(clashes, methods)
