"""Flexing joints: thin printed strips that bend instead of turning on a pin. mm, N, N·mm and degrees.

A strip is a chain of short rigid links joined by springs, which follows large bends and loads that
bend it unevenly.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from cadcore.report import Diagnostic, Report, Severity, Verdict, run_checks
from scipy.optimize import brentq, root

from looplink.mechanism import Linkage

SEGMENTS = 20
LOAD_STEP = math.radians(20)  # the most bend added between solves
MODULUS = 2100.0              # MPa: PolyLite PETG data sheet V5.4, printed flat (2117 ± 68)
STRAIN_LIMIT = 0.01           # a starting limit for repeated bending, until your own tests replace it
FLAT = 0.1                    # the most a strip's length may rise out of the layers, as a sine
STRAIGHT = 1.0                # degrees: nearer than this to drawn, a strip is resting


@dataclass(frozen=True)
class Bent:
    tip: tuple[float, float]  # mm, from the fixed end, which leaves along +x
    angle: float              # degrees the tip has turned
    peak_strain: float


@dataclass(frozen=True)
class Strip:
    thickness: float  # mm, measured on the print
    length: float     # mm of free strip
    width: float      # mm
    along: tuple[float, float, float]  # which way its length runs in the part as printed; layers stack along z
    modulus: float = MODULUS
    strain_limit: float = STRAIN_LIMIT

    def __post_init__(self):
        for name in ("thickness", "length", "width", "modulus", "strain_limit"):
            value = getattr(self, name)
            if not (value > 0 and math.isfinite(value)):
                raise ValueError(f"strip {name} must be greater than 0, got {value}")
        if self.length < 5 * self.thickness:
            raise ValueError(f"strip length {self.length} is under 5 times its thickness, too short to bend as a "
                             "strip; make it longer or thinner")
        if not all(map(math.isfinite, self.along)) or not any(self.along):
            raise ValueError("strip `along` needs a direction, such as (1, 0, 0)")

    @property
    def stiffness(self) -> float:
        """N·mm of torque per radian of even bend."""
        return self.modulus * self.width * self.thickness**3 / 12 / self.length

    def torque(self, angle: float) -> float:
        return self.stiffness * math.radians(angle)

    def strain(self, angle: float) -> float:
        """How far the outer face stretches when it bends evenly."""
        return self.thickness * math.radians(abs(angle)) / (2 * self.length)

    def length_for(self, angle: float) -> float:
        return self.thickness * math.radians(abs(angle)) / (2 * self.strain_limit)

    def bend(self, moment: float = 0.0, fy: float = 0.0) -> Bent:
        """Loads at the free end: a moment, and a force across the drawn strip that keeps its direction."""
        return self._solve(moment, fy, follows=False)

    def push(self, angle: float) -> Bent:
        """Bent to `angle` by a force at the end that stays square to the tip."""
        if not angle:
            return self.bend()
        turn = math.radians(abs(angle))
        miss = lambda force: self._solve(0.0, force, follows=True).angle - abs(angle)
        high = 2 * self.stiffness * turn / self.length  # the force for a small bend of this angle
        while miss(high) < 0:
            high *= 1.5
        bent = self._solve(0.0, brentq(miss, 0.0, high, xtol=1e-12), follows=True)
        side = math.copysign(1, angle)
        return Bent((bent.tip[0], side * bent.tip[1]), side * bent.angle, bent.peak_strain)

    def _solve(self, moment: float, force: float, follows: bool) -> Bent:
        h = self.length / SEGMENTS
        spring = self.stiffness * self.length / h
        links = np.array([h / 2, *[h] * (SEGMENTS - 1), h / 2])

        def shape(turns):
            angles = np.concatenate([[0.0], np.cumsum(turns)])
            points = np.cumsum(links[:, None] * np.stack([np.cos(angles), np.sin(angles)], 1), 0)
            return angles[-1], np.vstack([[0.0, 0.0], points])

        def moments(turns, share):
            """The bending moment at the fixed end and at every spring."""
            end, points = shape(turns)
            fx, fy = (-math.sin(end), math.cos(end)) if follows else (0.0, 1.0)
            arm = points[-1] - points[:-1]
            return share * moment + share * force * (arm[:, 0] * fy - arm[:, 1] * fx)

        expected = (abs(moment) + abs(force) * self.length) / self.stiffness
        turns = np.zeros(SEGMENTS)
        for share in np.linspace(0, 1, max(1, math.ceil(expected / LOAD_STEP)) + 1)[1:]:
            found = root(lambda t: t - moments(t, share)[1:] / spring, turns, tol=1e-12)
            if not found.success and np.abs(found.fun).max() > 1e-8:
                raise ValueError(f"strip: couldn't find its shape under this load: {found.message}")
            turns = found.x
        end, points = shape(turns)
        peak = float(np.abs(moments(turns, 1.0)).max()) * self.thickness / (2 * self.stiffness * self.length)
        return Bent((float(points[-1, 0]), float(points[-1, 1])), math.degrees(end), peak)


def check_flexures(linkage: Linkage, ranges: dict[str, tuple[float, float]], strips: dict[str, Strip]) -> Report:
    """Whether the strips standing in for these joints and closures survive the motors' ranges."""
    names = [j.name for j in linkage.joints] + [c.name for c in linkage.closures]
    if not strips:
        raise ValueError("give at least one strip, by the name of the joint or closure it replaces")
    if unknown := set(strips) - set(names):
        raise ValueError(f"no joint or closure called {sorted(unknown)[0]!r}; there are {', '.join(names)}")
    poses, missed, past = [], [], []
    for driven, found in linkage.sample(ranges):
        if isinstance(found, Exception):
            missed.append(str(found))
        else:
            poses.append(linkage.turns(found))
            if found.past_lock_up:
                past.append(driven)
    turns = {name: [pose[name] for pose in poses] for name in strips}
    return run_checks(linkage.name, [
        StrainCheck(strips, turns), LayersCheck(strips), RestCheck(turns), ReachedCheck(missed), ArrangementCheck(past)])


class StrainCheck:
    name, method = "strain", "sampled"

    def __init__(self, strips, turns):
        self.strips, self.turns = strips, turns

    def run(self):
        out = []
        for name, strip in self.strips.items():
            worst = max(self.turns[name], key=abs, default=0.0)
            even, limit = strip.strain(worst), strip.strain_limit
            told = {"value": even, "limit": limit, "method": self.method, "source": name}
            if even > limit * 1.001:
                out.append(Diagnostic("F001", Verdict.FAIL, f"{name} bends {abs(worst):.1f}°, which strains it "
                                      f"{even:.1%} against a limit of {limit:.1%}", **told,
                                      fix=f"make the strip at least {strip.length_for(worst):.1f} mm long, or thinner"))
                continue
            try:
                pushed = strip.push(worst).peak_strain
            except ValueError as e:  # this strip alone is undecided
                out.append(Diagnostic("F007", Verdict.UNKNOWN, f"{name}: couldn't work out a push at its end to "
                                      f"{abs(worst):.1f}°: {e}", method=self.method, source=name,
                                      fix="narrow the motor's range so it bends less"))
                continue
            if pushed > limit * 1.001:
                out.append(Diagnostic("F002", Verdict.PASS, f"{name} is within the limit only if it bends evenly; "
                                      f"pushed at its end it reaches {pushed:.1%}", Severity.WARNING,
                                      **{**told, "value": pushed}, fix="load it with a twisting moment, not a force "
                                      f"at one end, or make it {strip.length_for(worst) * pushed / even:.1f} mm long"))
        return out


class LayersCheck:
    name, method = "layers", "static"

    def __init__(self, strips):
        self.strips = strips

    def run(self):
        return [Diagnostic("F003", Verdict.FAIL, f"{name} would bend across its layers, where PETG breaks early",
                           method=self.method, source=name, fix="turn the print so the strip's length lies flat")
                for name, strip in self.strips.items()
                if abs(strip.along[2]) / math.hypot(*strip.along) > FLAT]


class RestCheck:
    name, method = "rest", "sampled"

    def __init__(self, turns):
        self.turns = turns

    def run(self):
        return [Diagnostic("F004", Verdict.PASS, f"{name} never comes back to straight, and PETG creeps when held "
                           "bent", Severity.WARNING, method=self.method, source=name,
                           fix="draw the part so the strip's resting position is straight")
                for name, angles in self.turns.items()
                if angles and (min(angles) > STRAIGHT or max(angles) < -STRAIGHT)]


class ReachedCheck:
    name, method = "reached", "sampled"

    def __init__(self, missed):
        self.missed = missed

    def run(self):
        if not self.missed:
            return []
        return [Diagnostic("F005", Verdict.UNKNOWN, f"{len(self.missed)} sampled positions couldn't be reached, so "
                           f"the bend there is unknown: {self.missed[0]}", method=self.method, source="closures",
                           fix="run `Linkage.check` on the same ranges and fix what it reports")]


class ArrangementCheck:
    name, method = "arrangement", "sampled"

    def __init__(self, past):
        self.past = past

    def run(self):
        if not self.past:
            return []
        where = ", ".join(f"{n} = {v:.1f}°" for n, v in self.past[0].items())
        return [Diagnostic("F006", Verdict.UNKNOWN, f"the way to {where} goes through a lock-up; the bends are for "
                           "one of the arrangements past it only", method=self.method, source="closures",
                           fix="keep the motor's range short of the lock-up")]
