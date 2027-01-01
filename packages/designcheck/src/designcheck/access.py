"""Assembly access: can a straight hex key reach each screw, and can each part slide into place.

Lengths are mm. Parts are meshes (or build123d shapes) where they sit when assembled.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import trimesh
from cadcore.report import Diagnostic, Report, Verdict, run_checks

from .clash import _mesh

# Across the flats, for ISO 4762 socket head cap screws.
HEX_KEYS = {"M2": 1.5, "M2.5": 2, "M3": 2.5, "M4": 3, "M5": 4, "M6": 5, "M8": 6}
LENGTH = 50.0     # of the tool's straight end
CLEARANCE = 0.5   # kept around the tool
STEP = 1.0        # the most a part moves between samples on its way in
OVERLAP = 1e-3    # mm3; less than this is two faces touching


def _direction(owner: str, out) -> np.ndarray:
    v = np.asarray(out, float)
    size = np.linalg.norm(v) if v.shape == (3,) else 0.0
    if not (math.isfinite(size) and size > 0):
        raise ValueError(f"{owner}: `out` needs a direction, such as (0, 0, 1)")
    return v / size


@dataclass(frozen=True)
class Screw:
    name: str
    head: tuple[float, float, float]  # the top of the head, where the key goes in
    out: tuple[float, float, float]   # from the head towards your hand
    size: str                         # M2 to M8

    def __post_init__(self):
        _direction(self.name, self.out)
        if len(self.head) != 3 or not all(map(math.isfinite, self.head)):
            raise ValueError(f"{self.name}: `head` needs a point, such as (0, 0, 5)")
        if self.size not in HEX_KEYS:
            raise ValueError(f"{self.name}: no hex key for {self.size!r}; use one of {', '.join(HEX_KEYS)}")


@dataclass(frozen=True)
class Insert:
    part: str
    out: tuple[float, float, float]   # the way it comes out, the reverse of how it goes in
    travel: float                     # how far out to start, at least; it goes on until clear
    past: tuple[str, ...] | None = None  # the parts already there; all the others if not given

    def __post_init__(self):
        _direction(self.part, self.out)
        if self.part in (self.past or ()):
            raise ValueError(f"{self.part}: `past` names the part itself; list only the parts already there")
        if not (self.travel > 0 and math.isfinite(self.travel)):
            raise ValueError(f"{self.part}: travel must be greater than 0, got {self.travel}")


def _overlap(a: trimesh.Trimesh, b: trimesh.Trimesh) -> np.ndarray | None:
    """Where two solids share volume, or None."""
    if (a.bounds[0] > b.bounds[1]).any() or (b.bounds[0] > a.bounds[1]).any():
        return None
    shared = trimesh.boolean.intersection([a, b], engine="manifold")
    return shared.bounds.mean(axis=0) if len(shared.faces) and abs(shared.volume) > OVERLAP else None


class ToolCheck:
    name, method = "tool access", "static"

    def __init__(self, meshes, screws, length, clearance):
        self.meshes, self.screws, self.length, self.clearance = meshes, screws, length, clearance

    def run(self):
        out = []
        for screw in self.screws:
            axis = _direction(screw.name, screw.out)
            radius = HEX_KEYS[screw.size] / math.sqrt(3) + self.clearance  # the corners of the hexagon
            start = np.asarray(screw.head, float) + 0.01 * axis
            tool = trimesh.creation.cylinder(radius, segment=[start, start + self.length * axis], sections=32)
            for name, mesh in self.meshes.items():
                if (at := _overlap(tool, mesh)) is not None:
                    out.append(Diagnostic("D100", Verdict.FAIL, f"the {screw.size} hex key for {screw.name} runs into "
                                          f"{name}", location=tuple(map(float, at)), method=self.method,
                                          source=screw.name, fix="open a way along the screw's axis, or turn the screw"))
        return out


class InsertCheck:
    name, method = "insertion", "sampled"

    def __init__(self, meshes, inserts):
        self.meshes, self.inserts = meshes, inserts

    def run(self):
        out = []
        for insert in self.inserts:
            others = insert.past if insert.past is not None else [n for n in self.meshes if n != insert.part]
            axis = _direction(insert.part, insert.out)
            part = self.meshes[insert.part]
            for name in others:
                # Go on until the part is past the other one, however short `travel` was.
                clear = float((self.meshes[name].vertices @ axis).max() - (part.vertices @ axis).min())
                travel = max(insert.travel, clear)
                steps = math.ceil(travel / STEP)
                for i in range(steps, -1, -1):
                    moved = part.copy()
                    moved.apply_translation(axis * travel * i / steps)
                    if (at := _overlap(moved, self.meshes[name])) is not None:
                        out.append(Diagnostic("D101", Verdict.FAIL, f"{insert.part} runs into {name} on its way in, "
                                              f"{travel * i / steps:.1f} mm from home",
                                              location=tuple(map(float, at)), method=self.method, source=insert.part,
                                              fix="change the way it goes in, the order, or the parts"))
                        break
        return out


def check_access(parts: dict, screws: list[Screw] = (), inserts: list[Insert] = (), length: float = LENGTH,
                 clearance: float = CLEARANCE) -> Report:
    """Whether each screw can be turned with everything in place, and each insert can get home."""
    if not screws and not inserts:
        raise ValueError("give at least one screw or insert to check")
    if not (length > 0 and clearance >= 0 and math.isfinite(length + clearance)):
        raise ValueError(f"length must be over 0 and clearance 0 or more, got {length} and {clearance}")
    named = [n for i in inserts for n in (i.part, *(i.past or ()))]
    if unknown := sorted(set(named) - set(parts)):
        raise ValueError(f"no part called {unknown[0]!r}; there are {', '.join(parts)}")
    meshes = {name: _mesh(name, part) for name, part in parts.items()}
    checks = [ToolCheck(meshes, screws, length, clearance)] if screws else []
    checks += [InsertCheck(meshes, inserts)] if inserts else []
    return run_checks("assembly", checks)
