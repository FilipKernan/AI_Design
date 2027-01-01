"""A robot as rigid links and joints. Lengths are mm and masses g, as everywhere; files get m and kg."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import trimesh
from cadcore.joint import RotatingJoint
from cadcore.mesh import sealed


def _name(name) -> None:
    if not (isinstance(name, str) and name.isidentifier()):
        raise ValueError(f"{name!r} can't be a name; use letters, digits and underscores, not starting with a digit")


def _positive(what: str, value) -> None:
    if not (math.isfinite(value) and value > 0):
        raise ValueError(f"{what} is {value}; give a number above 0")


def _mesh(part) -> trimesh.Trimesh:
    if isinstance(part, trimesh.Trimesh):
        return sealed(part)
    vertices, faces = part.tessellate(0.01, 0.1)  # a build123d shape
    return sealed(trimesh.Trimesh([tuple(v) for v in vertices], faces))


@dataclass(frozen=True)
class Link:
    """Parts that move as one body, given where they sit with every joint at 0."""
    name: str
    parts: tuple
    density: float  # g/cm3
    measured_mass: float | None = None  # g, the weight of the real print

    def __post_init__(self):
        _name(self.name)
        _positive(f"{self.name}: density", self.density)
        if self.measured_mass is not None:
            _positive(f"{self.name}: measured_mass", self.measured_mass)
        object.__setattr__(self, "parts", tuple(map(_mesh, self.parts)))
        if not self.parts:
            raise ValueError(f"{self.name}: a link needs at least one part")

    @property
    def mesh(self) -> trimesh.Trimesh:
        return trimesh.util.concatenate(list(self.parts))

    @property
    def unsound(self) -> bool:
        """Whether any part is open or inside out, so its volume means nothing."""
        return not all(p.is_volume for p in self.parts)


def mass_properties(link: Link) -> tuple[float, np.ndarray, np.ndarray]:
    """(kg, centre of mass in m, inertia about that centre in kg m2), with axes along the world's."""
    volumes = np.array([p.volume for p in link.parts])  # mm3
    centres = np.array([p.center_mass for p in link.parts])  # mm
    centre = volumes @ centres / volumes.sum()
    inertia = np.zeros((3, 3))  # mm5, for a density of 1
    for part, volume, own in zip(link.parts, volumes, centres):
        offset = own - centre
        part = part.copy()
        part.density = 1
        inertia += part.moment_inertia + volume * (offset @ offset * np.eye(3) - np.outer(offset, offset))
    grams = link.density * volumes.sum() / 1000
    scale = 1.0 if link.measured_mass is None else link.measured_mass / grams
    kg_per_mm3 = link.density * 1e-6 * scale
    return grams * scale / 1000, centre / 1000, inertia * kg_per_mm3 * 1e-6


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
        _name(self.name)
        numbers = (*self.origin, *self.axis, *self.limits)
        if not all(map(math.isfinite, numbers)) or not np.linalg.norm(self.axis):
            raise ValueError(f"closure {self.name!r} needs finite numbers and an axis with a direction")
        if self.limits[0] > self.limits[1]:
            raise ValueError(f"closure {self.name!r} has limits {self.limits}; give the lower one first")
        if self.link_a == self.link_b:
            raise ValueError(f"closure {self.name!r} joins {self.link_a!r} to itself")


@dataclass(frozen=True)
class Robot:
    name: str
    links: tuple[Link, ...]
    joints: tuple[RotatingJoint, ...]
    closures: tuple[Closure, ...] = ()
    effort: float | None = None    # N m, the most a joint can push
    velocity: float | None = None  # rad/s, the fastest it turns

    def __post_init__(self):
        _name(self.name)
        for field in ("links", "joints", "closures"):
            object.__setattr__(self, field, tuple(getattr(self, field)))
        for field in ("effort", "velocity"):
            if getattr(self, field) is not None:
                _positive(field, getattr(self, field))
        names = [link.name for link in self.links]
        hinges = [j.name for j in self.joints] + [c.name for c in self.closures]
        for j in self.joints:
            _name(j.name)
        # SDF wants links and joints in one namespace, and some file systems ignore case.
        every = [n.casefold() for n in names + hinges]
        if twice := sorted({n for n in every if every.count(n) > 1}):
            raise ValueError(f"two links or joints share the same name, ignoring case: {', '.join(twice)}")
        for j, ends in [(j, (j.parent, j.child)) for j in self.joints] + [(c, (c.link_a, c.link_b)) for c in self.closures]:
            if unknown := set(ends) - set(names):
                raise ValueError(f"{j.name!r} names an unknown link {unknown.pop()!r}")
        children = [j.child for j in self.joints]
        if len(set(children)) != len(children):
            raise ValueError("a link hangs from two joints; give one of them as a Closure")
        roots = [n for n in names if n not in children]
        if len(roots) != 1 or len(self.tree) != len(names):
            raise ValueError(f"the joints must make one tree with one root; found roots: {', '.join(roots) or 'none'}")
        for n in names + hinges:
            if n.casefold() in ("world", f"{roots[0]}_to_world".casefold()) or (n.startswith("__") and n.endswith("__")):
                raise ValueError(f"{n!r} is a reserved name in the exported files; choose another")

    @property
    def root(self) -> Link:
        children = {j.child for j in self.joints}
        return next(link for link in self.links if link.name not in children)

    @property
    def tree(self) -> list[tuple[Link, RotatingJoint | None]]:
        """Every link reachable from the root with the joint it hangs from, parents first."""
        by_name = {link.name: link for link in self.links}
        children = {j.child for j in self.joints}
        out = [(link, None) for link in self.links if link.name not in children][:1]
        for link, _ in out:  # grows as it goes
            out += [(by_name[j.child], j) for j in self.joints if j.parent == link.name]
        return out

    def origin(self, link_name: str) -> np.ndarray:
        """Where a link's frame sits, in m: at its joint, or the world's origin for the root."""
        return next((np.asarray(j.origin, float) / 1000 for j in self.joints if j.child == link_name), np.zeros(3))
