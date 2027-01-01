"""Quantities with units that work both as numbers and as formulas for the Z3 solver."""
from __future__ import annotations

import sys
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Callable

import z3
from cadcore.units import NAMES, SHOWN, UNITS

_PACKAGE = str(Path(__file__).parent)


@dataclass(frozen=True)
class Span:
    file: str
    line: int
    text: str


def caller() -> Span:
    """The nearest line of the user's own code."""
    import linecache

    f = sys._getframe(1)
    while f and f.f_code.co_filename.startswith(_PACKAGE):
        f = f.f_back
    name, line = f.f_code.co_filename, f.f_lineno
    return Span(name, line, linecache.getline(name, line).strip())


class DesignError(Exception):
    """A mistake in how the design is written, found while reading it."""

    def __init__(self, code: str, message: str, help: str = ""):
        super().__init__(message)
        self.code, self.message, self.help, self.span = code, message, help, caller()


def show(value: float, dims) -> str:
    unit, size = SHOWN.get(dims, ("(mm, g, s units)", 1))
    return f"{value / float(size):.4g} {unit}".strip()


class Expr:
    """term: Z3 formula, value: function from parameter values to a number, dims: powers of mm, g, s."""

    __hash__ = None

    def __init__(self, term, value: Callable[[dict], float], dims=(0, 0, 0), params: frozenset = frozenset()):
        self.term, self.value, self.dims, self.params = term, value, dims, params

    @staticmethod
    def of(x) -> "Expr":
        if isinstance(x, Expr):
            return x
        if isinstance(x, bool) or not isinstance(x, (int, float, Fraction)):
            raise DesignError("D002", f"can't use a {type(x).__name__} in a design formula")
        exact = Fraction(str(x)) if isinstance(x, float) else Fraction(x)
        return Expr(z3.Q(exact.numerator, exact.denominator), lambda env, v=float(exact): v)

    def _same(self, other, verb: str) -> "Expr":
        other = Expr.of(other)
        if other.dims != self.dims:
            a, b = (NAMES.get(e.dims, "a mixed quantity") for e in (self, other))
            hint = "multiply the plain number by a unit, such as `5 * mm`" if (0, 0, 0) in (self.dims, other.dims) else ""
            raise DesignError("D001", f"can't {verb} {a} and {b}", hint)
        return other

    def _join(self, other, term, fn, dims) -> "Expr":
        a, b = self.value, other.value
        return Expr(term, lambda env: fn(a(env), b(env)), dims, self.params | other.params)

    def __add__(self, o):
        o = self._same(o, "add")
        return self._join(o, self.term + o.term, lambda a, b: a + b, self.dims)

    def __sub__(self, o):
        o = self._same(o, "subtract")
        return self._join(o, self.term - o.term, lambda a, b: a - b, self.dims)

    def __mul__(self, o):
        o = Expr.of(o)
        return self._join(o, self.term * o.term, lambda a, b: a * b, tuple(i + j for i, j in zip(self.dims, o.dims)))

    def __truediv__(self, o):
        o = Expr.of(o)
        return self._join(o, self.term / o.term, lambda a, b: a / b, tuple(i - j for i, j in zip(self.dims, o.dims)))

    def __pow__(self, n):
        if not isinstance(n, int) or n < 1:
            raise DesignError("D002", "powers must be whole numbers of 1 or more")
        out = self
        for _ in range(n - 1):
            out = out * self
        return out

    __radd__ = __add__

    def __rsub__(self, o):
        return Expr.of(o) - self

    def __rmul__(self, o):
        return self * o

    def __rtruediv__(self, o):
        return Expr.of(o) / self

    def __neg__(self):
        return self * -1

    def __ge__(self, o):
        return Constraint(self, ">=", self._same(o, "compare"))

    def __le__(self, o):
        return Constraint(self, "<=", self._same(o, "compare"))

    def __gt__(self, o):
        return Constraint(self, ">", self._same(o, "compare"))

    def __lt__(self, o):
        return Constraint(self, "<", self._same(o, "compare"))

    def __eq__(self, o):
        raise DesignError("D002", "exact equality rarely holds for real parts", "use two limits, or `measured(equals=...)`")

    def number(self, env=None) -> float:
        return self.value(env or {})


@dataclass(eq=False)
class Constraint:
    left: Expr
    op: str
    right: Expr

    @property
    def term(self):
        a, b = self.left.term, self.right.term
        return {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b}[self.op]

    @property
    def params(self):
        return self.left.params | self.right.params

    def holds(self, env) -> bool:
        a, b = self.left.value(env), self.right.value(env)
        return {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b}[self.op]

    def __bool__(self):
        raise DesignError("D002", "a limit can't be used as true or false", "write each limit as its own `require`, not `a < b < c` or `and`")


def _unit(size, dims) -> Expr:
    e = Expr.of(size)
    e.dims = dims
    return e


mm, cm, m, g, kg, s, N, Nm = (_unit(*UNITS[n]) for n in ("mm", "cm", "m", "g", "kg", "s", "N", "Nm"))
