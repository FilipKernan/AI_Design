"""Closed loops of hinged links. Parts are drawn assembled, with every joint at 0. mm and degrees.

A tree of joints places the links; each closure is a hinge that must stay together. Solving finds the
undriven angles that close every loop, walking from the last position in small steps so the mechanism
stays in the arrangement it was drawn in.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

import numpy as np
from cadcore.joint import Closure, RotatingJoint
from cadcore.report import Diagnostic, Report, Severity, Verdict, run_checks
from scipy.optimize import least_squares

TOLERANCE = 0.001  # mm a loop may be open
STEP = 2.0         # degrees the motors move between solves
SPACING = 0.5      # degrees the motors must have moved to tell which way a mechanism is going
ARM = 10.0         # mm along a closure's axis to its second point, which makes it a hinge
FREE = 1e-6        # a singular value this small beside the largest means something can still move
NEAR_LOCK = 0.05   # and below this the motors are losing control
SAMPLES = 13       # positions along each driven joint's range


class NoSolution(ValueError):
    """The loops can't close here. There is no nearest guess."""


class OutOfLimits(NoSolution):
    """The loops close only with a joint past its limits."""


@dataclass(frozen=True)
class Pose:
    angles: dict[str, float]  # every joint, degrees
    gap: float                # mm, the widest a loop is open
    margin: float             # smallest over largest singular value: 0 is locked up or loose
    past_lock_up: bool = False  # the way here went through one, where either arrangement was possible
    # Up to two earlier positions on the way here, oldest first, so a solve from here knows which way it was going.
    trail: tuple[dict[str, float], ...] = field(default=(), repr=False, compare=False)


@dataclass(frozen=True)
class Linkage:
    name: str
    links: tuple[str, ...]
    joints: tuple[RotatingJoint, ...]
    closures: tuple[Closure, ...]
    drivers: tuple[str, ...]  # the joints with motors

    def __post_init__(self):
        for field in ("links", "joints", "closures", "drivers"):
            object.__setattr__(self, field, tuple(getattr(self, field)))
        names = [j.name for j in self.joints]
        for what, given in (("link", self.links), ("driver", self.drivers),
                            ("joint or closure", names + [c.name for c in self.closures])):
            if twice := sorted({n for n in given if given.count(n) > 1}):
                raise ValueError(f"{what} given twice: {', '.join(twice)}")
        if not self.closures:
            raise ValueError("there is no loop: give at least one closure")
        if unknown := set(self.drivers) - set(names):
            raise ValueError(f"no joint called {sorted(unknown)[0]!r} to drive")
        children = [j.child for j in self.joints]
        ends = [e for j in self.joints for e in (j.parent, j.child)]
        ends += [e for c in self.closures for e in (c.link_a, c.link_b)]
        if unknown := set(ends) - set(self.links):
            raise ValueError(f"unknown link {sorted(unknown)[0]!r}")
        if len(set(children)) != len(children):
            raise ValueError("each link hangs from one joint; give extra connections as closures")
        for link in self.links:
            self._chain(link)
        if len(roots := [n for n in self.links if n not in children]) != 1:
            raise ValueError(f"the joints must make one tree with one root; found roots: {', '.join(roots)}")

    def _chain(self, link: str) -> list[RotatingJoint]:
        """The joints that move a link, from the fixed end outwards."""
        above = {j.child: j for j in self.joints}
        chain = []
        while link in above:
            if above[link] in chain:
                raise ValueError(f"the joints go in a circle at {link!r}; make one of them a closure")
            chain.append(above[link])
            link = above[link].parent
        return chain[::-1]

    def _matrix(self, link: str, angles: dict) -> np.ndarray:
        out = np.eye(4)
        for j in self._chain(link):
            out = out @ j.transform(angles.get(j.name, 0.0))
        return out

    def transform(self, link: str, pose: Pose) -> np.ndarray:
        """4 x 4 matrix from where the link was drawn to where it is."""
        return self._matrix(link, pose.angles)

    def _residual(self, c: Closure, angles: dict) -> np.ndarray:
        axis = np.asarray(c.axis, float) / np.linalg.norm(c.axis)
        points = np.array([[*(np.asarray(c.origin, float) + side * ARM * axis), 1] for side in (-1, 1)])
        return ((self._matrix(c.link_a, angles) - self._matrix(c.link_b, angles)) @ points.T)[:3].T.ravel()

    def _residuals(self, angles: dict) -> np.ndarray:
        return np.concatenate([self._residual(c, angles) for c in self.closures])

    @staticmethod
    def _gap(residual: np.ndarray) -> float:
        return float(np.linalg.norm(residual.reshape(-1, 3), axis=1).max())

    @property
    def _free(self) -> list[str]:
        return [j.name for j in self.joints if j.name not in self.drivers]

    def _jacobian(self, angles: dict) -> np.ndarray:
        """How the gaps change with each undriven joint, in mm per radian."""
        h = 1e-6
        columns = []
        for name in self._free:
            ahead, behind = ({**angles, name: angles.get(name, 0) + side * math.degrees(h)} for side in (1, -1))
            columns.append((self._residuals(ahead) - self._residuals(behind)) / (2 * h))
        return np.array(columns).T

    def _close(self, driven: dict, start: dict) -> dict:
        """The angles that close the loops near `start`, with the motors where `driven` says."""
        free = self._free
        angles = lambda x: {**driven, **dict(zip(free, x))}
        if free:
            found = least_squares(lambda x: self._residuals(angles(x)), [start.get(n, 0.0) for n in free],
                                  xtol=1e-14, ftol=1e-14, gtol=1e-14)
            out = angles(map(float, found.x))
        else:
            out = dict(driven)
        gap = self._gap(self._residuals(out))
        if gap > TOLERANCE:
            where = ", ".join(f"{n} = {v:g}°" for n, v in driven.items())
            raise NoSolution(f"the loops can't close at {where}; the nearest is {gap:.3f} mm apart")
        return out

    def solve(self, driven: dict, start: Pose | None = None) -> Pose:
        """The position with each driven joint at its angle, reached in small steps from `start` or as drawn."""
        if missing := set(self.drivers) - set(driven):
            raise ValueError(f"give an angle for {', '.join(sorted(missing))}")
        if extra := set(driven) - set(self.drivers):
            raise ValueError(f"{', '.join(sorted(extra))}: only driven joints can be set")
        for j in self.joints:
            if j.name in driven and not j.limits[0] <= driven[j.name] <= j.limits[1]:
                raise ValueError(f"{j.name} = {driven[j.name]} is outside its limits {j.limits}")
        angles = dict(start.angles) if start else {j.name: 0.0 for j in self.joints}
        came_from = {n: angles[n] for n in self.drivers}
        steps = max(1, math.ceil(max((abs(driven[n] - came_from[n]) for n in self.drivers), default=0) / STEP))
        passed = bool(start and start.past_lock_up)
        trail = list(start.trail) if start else []
        for i in range(1, steps + 1):
            here = {n: came_from[n] + (driven[n] - came_from[n]) * i / steps for n in self.drivers}
            found = self._close(here, self._predict(trail, angles, here))
            passed = passed or self._locks_between(angles, found)
            if not trail or self._travel(trail[-1], angles) >= SPACING:
                trail = [*trail[-1:], angles]
            angles = found
            self._within_limits(angles, here)
        margin = self._margin(angles)
        return Pose(angles, self._gap(self._residuals(angles)), margin, passed, tuple(trail))

    def _travel(self, here: dict, there: dict) -> float:
        """How far the motors are apart between two positions, degrees."""
        return math.hypot(*(there[n] - here[n] for n in self.drivers))

    def _predict(self, trail: list[dict], angles: dict, driven: dict) -> dict:
        """Carry on the way it was going, which keeps the same arrangement where two of them cross."""
        for before in reversed(trail):
            if self._travel(before, angles) >= SPACING:  # nearer than this, solver noise swamps the direction
                went = {n: angles[n] - before[n] for n in self.drivers}
                goes = {n: driven[n] - angles[n] for n in self.drivers}
                ratio = sum(went[n] * goes[n] for n in self.drivers) / sum(v * v for v in went.values())
                return {n: angles[n] + ratio * (angles[n] - before[n]) for n in angles}
        return angles

    def _margin(self, angles: dict) -> float:
        if not self._free:
            return 1.0
        values = np.linalg.svd(self._jacobian(angles), compute_uv=False)
        full = len(values) == len(self._free) and values[0] > 0
        return float(values[-1] / values[0]) if full else 0.0

    def _locks_between(self, here: dict, there: dict) -> bool:
        """Whether a lock-up lies between two nearby positions: the Jacobian turns over, or nearly vanishes."""
        if not self._free:
            return False
        u, values, vt = np.linalg.svd(self._jacobian(here), full_matrices=False)
        if len(values) < len(self._free) or values[-1] <= FREE * values[0]:
            return True
        turned = np.linalg.det(u.T @ self._jacobian(there) @ vt.T)
        return bool(turned <= 0) or self._margin(there) < FREE

    def turns(self, pose: Pose) -> dict[str, float]:
        """How far every joint and closure has turned from as drawn, degrees."""
        out = {j.name: pose.angles[j.name] for j in self.joints}
        return {**out, **self._closure_turns(pose.angles)}

    def _closure_turns(self, angles: dict) -> dict[str, float]:
        out = {}
        for c in self.closures:
            axis = np.asarray(c.axis, float) / np.linalg.norm(c.axis)
            r = self._matrix(c.link_a, angles)[:3, :3].T @ self._matrix(c.link_b, angles)[:3, :3]
            sine = axis @ [r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]] / 2
            out[c.name] = math.degrees(math.atan2(sine, (np.trace(r) - 1) / 2))
        return out

    def _within_limits(self, angles: dict, driven: dict) -> None:
        turned = {j.name: (angles[j.name], j.limits) for j in self.joints}
        closed = self._closure_turns(angles)
        turned.update({c.name: (closed[c.name], c.limits) for c in self.closures})
        for name, (angle, (low, high)) in turned.items():
            if not low - 1e-6 <= angle <= high + 1e-6:
                raise OutOfLimits(f"{name} would need {angle:.1f}°, outside its limits of {low:g} to {high:g}, "
                                  f"at {_where(driven)}")

    def sample(self, ranges: dict[str, tuple[float, float]]):
        """Each sampled position of the motors, with its pose or why there is none."""
        if set(ranges) != set(self.drivers):
            raise ValueError(f"give a range for each driven joint: {', '.join(self.drivers)}")
        grid = [np.linspace(*ranges[n], SAMPLES if len(self.drivers) < 3 else 5) for n in self.drivers]
        for values in itertools.product(*grid):
            driven = {n: float(v) for n, v in zip(self.drivers, values)}
            try:
                yield driven, self.solve(driven)
            except NoSolution as e:
                yield driven, e

    def check(self, ranges: dict[str, tuple[float, float]]) -> Report:
        """Move each driven joint over its range, every combination, and report what goes wrong."""
        poses, open_at, past = [], [], []
        for driven, found in self.sample(ranges):
            if isinstance(found, OutOfLimits):
                past.append(str(found))
            elif isinstance(found, NoSolution):
                open_at.append((driven, str(found)))
            else:
                poses.append((driven, found))
        return run_checks(self.name, [ClosesCheck(open_at), LimitsCheck(past), LooseCheck(self), LockCheck(poses),
                                      BranchCheck(poses)])


def _where(driven: dict) -> str:
    return ", ".join(f"{n} = {v:.1f}°" for n, v in driven.items())


class ClosesCheck:
    name, method = "closes", "sampled"

    def __init__(self, open_at):
        self.open_at = open_at

    def run(self):
        if not self.open_at:
            return []
        driven = self.open_at[0][0]
        return [Diagnostic("L001", Verdict.FAIL, f"the loops can't close at {_where(driven)}, and at "
                           f"{len(self.open_at)} sampled positions in all", method=self.method, source="closures",
                           fix="narrow the motor's range or change the link lengths")]


class LooseCheck:
    name, method = "driven", "sampled"

    def __init__(self, linkage: Linkage):
        self.linkage = linkage

    def run(self):
        """As drawn, every undriven joint must be fixed by the motors."""
        free = self.linkage._free
        if not free:
            return []
        _, values, rows = np.linalg.svd(self.linkage._jacobian({}))
        rank = int(sum(v > FREE * values[0] for v in values)) if values[0] > 0 else 0
        if rank == len(free):
            return []
        loose = sorted({n for row in rows[rank:] for n, v in zip(free, row) if abs(v) > 0.1})
        return [Diagnostic("L003", Verdict.FAIL, f"{', '.join(loose)} can move with every motor held still",
                           method=self.method, source="joints", fix="add a motor or another connection")]


class LockCheck:
    name, method = "lock-up", "sampled"

    def __init__(self, poses):
        self.poses = poses

    def run(self):
        near = [(driven, pose) for driven, pose in self.poses if pose.margin < NEAR_LOCK]
        if not near or all(pose.margin < FREE for _, pose in self.poses):  # always loose is LooseCheck's finding
            return []
        driven, pose = min(near, key=lambda item: item[1].margin)
        return [Diagnostic("L002", Verdict.PASS, f"near lock-up at {_where(driven)}: forces rise sharply and it may "
                           "flip to its other arrangement", Severity.WARNING, value=pose.margin, limit=NEAR_LOCK,
                           method=self.method, source="closures", fix="keep the motor's range away from this position")]


class LimitsCheck:
    name, method = "limits", "sampled"

    def __init__(self, past):
        self.past = past

    def run(self):
        if not self.past:
            return []
        return [Diagnostic("L005", Verdict.FAIL, self.past[0], method=self.method, source="joints",
                           fix="narrow the motor's range, or widen the limits if the joint really can turn that far")]


class BranchCheck:
    name, method = "arrangement", "sampled"

    def __init__(self, poses):
        self.poses = poses

    def run(self):
        past = [driven for driven, pose in self.poses if pose.past_lock_up]
        if not past:
            return []
        return [Diagnostic("L004", Verdict.UNKNOWN, f"the way to {_where(past[0])} goes through a lock-up, past which "
                           "it can go either way; what is shown assumes it keeps going as it was", method=self.method,
                           source="closures", fix="keep the motor's range short of the lock-up, or hold the "
                           "arrangement with a second loop or a stop")]
