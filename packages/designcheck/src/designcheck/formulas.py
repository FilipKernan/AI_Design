"""Hand calculations: tested formulas, so no model has to work out a number itself.

Lengths are mm, masses g, forces N, torques N·mm, stresses MPa. Every result carries its formula and
inputs, and a limit it is judged against must say where it came from.
"""
from __future__ import annotations

import functools
import math
from dataclasses import dataclass, field

from cadcore.report import Diagnostic, Report, Verdict, run_checks

GRAVITY = 9.80665  # m/s2, standard gravity
SLENDER = 5        # a beam shorter than this many thicknesses bends in shear as well
SMALL = 0.1        # the most a tip may sag, as a share of the length, for the beam formulas to hold
PULLOUT_SAFETY = 3  # the pull-out formula is an upper estimate, so it needs more margin


@dataclass(frozen=True)
class Calculation:
    name: str
    value: float
    unit: str
    formula: str
    inputs: dict = field(default_factory=dict)
    doubt: str = ""  # why the formula may not hold for these inputs

    def __str__(self) -> str:
        given = ", ".join(f"{k}={v:g}" for k, v in self.inputs.items())
        return f"{self.name} = {self.value:.4g} {self.unit} from {self.formula} with {given}"


@dataclass(frozen=True)
class Limit:
    value: float
    unit: str
    source: str  # a data sheet, a bench test, a motor's page

    def __post_init__(self):
        _check(positive={"limit": self.value})
        if not self.source.strip():
            raise ValueError("a limit needs a source, such as a data sheet or your own test")


def _check(positive: dict | None = None, not_negative: dict | None = None):
    for values, ok, needs in ((positive, lambda v: v > 0, "greater than 0"),
                              (not_negative, lambda v: v >= 0, "0 or more")):
        for name, value in (values or {}).items():
            if not (math.isfinite(value) and ok(value)):
                raise ValueError(f"{name} must be {needs}, got {value}")


def _beam(length: float, thickness: float, sag: float | None = None) -> str:
    if length < SLENDER * thickness:
        return f"the beam is under {SLENDER} thicknesses long, where shear matters"
    if sag is not None and sag > SMALL * length:
        return f"it sags over {SMALL:.0%} of its length, past what the formula covers"
    return ""


def _finite(formula):
    """Refuse inputs so extreme that the arithmetic overflows or divides by nothing."""
    @functools.wraps(formula)
    def run(*args, **kwargs) -> Calculation:
        try:
            out = formula(*args, **kwargs)
        except ArithmeticError:
            out = None
        if out is None or not math.isfinite(out.value):
            raise ValueError(f"{formula.__name__}: an input is too large or too small to work with")
        return out

    return run


@_finite
def cantilever_stress(force: float, length: float, width: float, thickness: float) -> Calculation:
    """Peak stress in a straight beam held at one end with a force at the other, bending across `thickness`."""
    given = {"force": force, "length": length, "width": width, "thickness": thickness}
    _check(positive=given)
    return Calculation("cantilever_stress", 6 * force * length / (width * thickness**2), "MPa",
                       "6 × force × length / (width × thickness²), Euler-Bernoulli beam", given,
                       _beam(length, thickness))


@_finite
def cantilever_deflection(force: float, length: float, width: float, thickness: float,
                          modulus: float) -> Calculation:
    """How far the loaded end of that beam moves."""
    given = {"force": force, "length": length, "width": width, "thickness": thickness, "modulus": modulus}
    _check(positive=given)
    sag = force * length**3 / (3 * modulus * width * thickness**3 / 12)
    return Calculation("cantilever_deflection", sag, "mm",
                       "force × length³ / (3 × modulus × width × thickness³ / 12), Euler-Bernoulli beam", given,
                       _beam(length, thickness, sag))


@_finite
def holding_torque(mass: float, reach: float) -> Calculation:
    """Torque to hold a mass level at `reach` from a joint. The arm's own weight is not included."""
    given = {"mass": mass, "reach": reach}
    _check(positive=given)
    return Calculation("holding_torque", mass / 1000 * GRAVITY * reach, "N·mm", "mass × g × reach", given)


@_finite
def wheel_torque(mass: float, wheel_radius: float, slope: float, rolling: float, wheels: float) -> Calculation:
    """Torque each driven wheel needs to climb a slope of `slope` degrees at a steady speed, without slip."""
    given = {"mass": mass, "wheel_radius": wheel_radius, "slope": slope, "rolling": rolling, "wheels": wheels}
    _check(positive={"mass": mass, "wheel_radius": wheel_radius, "wheels": wheels},
           not_negative={"slope": slope, "rolling": rolling})
    if slope >= 90 or wheels != int(wheels):
        raise ValueError("slope must be under 90 degrees and wheels a whole number")
    turn = math.radians(slope)
    force = mass / 1000 * GRAVITY * (math.sin(turn) + rolling * math.cos(turn))
    return Calculation("wheel_torque", force * wheel_radius / wheels, "N·mm",
                       "mass × g × (sin slope + rolling × cos slope) × wheel_radius / wheels", given)


@_finite
def thread_pullout(diameter: float, engaged: float, shear_strength: float) -> Calculation:
    """Rough force to strip a thread out of plastic: the cylinder it would shear. Measure your own."""
    given = {"diameter": diameter, "engaged": engaged, "shear_strength": shear_strength}
    _check(positive=given)
    return Calculation("thread_pullout", math.pi * diameter * engaged * shear_strength, "N",
                       "π × diameter × engaged × shear_strength, an upper estimate", given)


FORMULAS = {fn.__name__: fn for fn in (cantilever_stress, cantilever_deflection, holding_torque, wheel_torque,
                                       thread_pullout)}


class CapacityCheck:
    """A calculated load or stress against a limit divided by the safety factor."""
    name, method = "capacity", "static"

    def __init__(self, calc: Calculation, limit: Limit, safety: float, at_least: bool):
        self.calc, self.limit, self.safety, self.at_least = calc, limit, safety, at_least

    def run(self):
        calc, limit = self.calc, self.limit
        told = {"value": calc.value, "unit": calc.unit, "method": self.method, "source": limit.source}
        if calc.doubt:
            return [Diagnostic("D091", Verdict.UNKNOWN, f"{calc.name}: {calc.doubt}", **told,
                               fix="use a simulation or a bench test for this shape")]
        # A thread's pull-out is what it can take, so there the load is the limit.
        allowed = limit.value * self.safety if self.at_least else limit.value / self.safety
        # The name is all a pass carries, so it says what was judged and against what.
        self.name = (f"capacity: {calc.value:.4g} against {allowed:.4g} {calc.unit} (limit {limit.value:g}, safety "
                     f"{self.safety:g}, from {limit.source})")
        if calc.value >= allowed if self.at_least else calc.value <= allowed:
            return []
        word = "under" if self.at_least else "over"
        return [Diagnostic("D090", Verdict.FAIL, f"{calc}: {word} {allowed:.4g} {calc.unit}, which keeps a safety "
                           f"factor of {self.safety:g} on {limit.value:g}", limit=allowed, **told,
                           fix="change the part, the load or the motor")]


def judge(calc: Calculation, limit: Limit, safety: float) -> Report:
    """Whether the result keeps `safety` clear of the limit. For a pull-out the limit is the load on the thread."""
    if not (math.isfinite(safety) and safety >= 1):
        raise ValueError(f"a safety factor must be 1 or more, got {safety}")
    pullout = calc.name == "thread_pullout"
    if pullout and safety < PULLOUT_SAFETY:
        raise ValueError(f"a pull-out needs a safety factor of at least {PULLOUT_SAFETY}, got {safety}")
    if limit.unit != calc.unit:
        raise ValueError(f"{calc.name} is in {calc.unit}, but the limit is in {limit.unit}")
    return run_checks(calc.name, [CapacityCheck(calc, limit, safety, pullout)])
