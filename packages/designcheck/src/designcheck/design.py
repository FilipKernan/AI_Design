from __future__ import annotations

import copy
import itertools
import json
import math
import os
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from types import SimpleNamespace

import z3
from cadcore import report as shared

from .expr import Constraint, DesignError, Expr, Span, caller, show

TIMEOUT_MS = 5000
# What to do about a finding that carries no more specific help.
HOW_TO_FIX = {
    "D001": "change one side so both are the same kind of quantity",
    "D002": "rewrite the line shown so it has a value at every allowed setting",
    "D010": "relax one of these requirements, or widen a parameter's range",
    "D020": "change a parameter or relax the requirement",
    "D021": "leave more margin, or tighten a tolerance",
    "D022": "change the value to one inside its range, or widen the range",
    "D030": "add the missing requirement, or narrow a parameter's range",
    "D031": "simplify the formula or narrow the ranges, then run again",
    "D040": "change the geometry or a parameter so the measurement is inside its limit",
    "D041": "change the formula or the geometry until the two agree",
    "D042": "change the code that builds or measures this part, using the error above",
    "D050": "change the part as the print finding says",
    "D060": "change the parts or narrow the joint's limits so they stay apart",
    "D061": "check these pairs at more poses, or reduce the joints between them",
    "D070": "change or remove one of the constraints named",
    "D071": "change the sketch: dimension or constrain what can still move",
    "D072": "change the rough sketch or a dimension so the outline keeps its shape",
    "D073": "change the rough sketch to sit closer to the dimensions",
    "D080": "build the part at that size and fix the geometry, or narrow the range",
    "D081": "build the part at that size and fix the geometry, or narrow the range",
    "D082": "add a geometry check, or widen a range so some size meets the requirements",
    "D083": "install the tool or fix what is named, then sweep again",
    "D090": "change the part, the load or the motor",
    "D091": "use a simulation or a bench test for this shape",
    "D092": "tighten a tolerance or leave more margin",
    "D093": "give a parameter a `tol`, or add a `require`",
    "D100": "open a way along the screw's axis, or turn the screw",
    "D101": "change the way the part goes in, the order, or the parts",
}
UNDECIDED = ("D001", "D002", "D031", "D042", "D073")  # not a pass, and not shown to fail either

EXPLAIN = {
    "D001": "Units don't match, like adding a length to a mass.",
    "D002": "The design is written in a way that can't be checked.",
    "D010": "These requirements can't all be true, whatever values you pick inside the allowed ranges.",
    "D020": "A requirement is false for the current values.",
    "D021": "A requirement holds for the exact values but can fail within the stated tolerances.",
    "D022": "A parameter is outside its own allowed range.",
    "D030": "A claim isn't always true. The note gives values that break it.",
    "D031": "The solver ran out of time, so this is unknown. Treat it as not checked.",
    "D040": "A measurement on the real geometry is outside its limit.",
    "D041": "The geometry and the formula disagree, so results based on the formula can't be trusted.",
    "D042": "Building or measuring the geometry raised an exception.",
    "D050": "printcheck found a printing problem.",
    "D060": "Two parts hit each other, or come closer than the required gap, somewhere in their motion.",
    "D061": "Some pairs could only be checked at samples, so passing them is not a guarantee.",
    "D070": "Sketch constraints clash, so no shape satisfies them all.",
    "D071": "The sketch can still move: it needs more dimensions or constraints.",
    "D072": "The sketch solves, but flipped or with an outline that crosses itself.",
    "D073": "The sketch solver found no answer, so this is unknown. Treat it as not passed.",
    "D080": "In a sweep, building or measuring the geometry raised an exception at another size.",
    "D081": "In a sweep, a geometry check fails at another size.",
    "D082": "A sweep found nothing or too little to build, so this is unknown.",
    "D083": "In a sweep, a check couldn't be decided at some size, so this is unknown.",
    "D090": "A hand calculation leaves less than the safety factor asked for.",
    "D091": "A hand calculation's formula doesn't hold for this shape, so this is unknown.",
    "D092": "Too many parts made within tolerance would miss a requirement.",
    "D093": "Tolerance odds had nothing to vary or nothing to meet, so this is unknown.",
    "D100": "A straight hex key can't reach a screw head.",
    "D101": "A part runs into another on its way into place.",
}


def _near(path: str) -> str:
    """The path relative to here, or as it is when Windows has it on another drive."""
    try:
        return os.path.relpath(path)
    except ValueError:
        return path


@dataclass
class Fix:
    param: str
    value: float
    unit: str
    message: str
    verified: bool = True  # checked against every requirement that passes now


@dataclass
class Diagnostic:
    code: str
    level: str  # error or warning
    message: str
    spans: list[Span] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    help: list[str] = field(default_factory=list)
    fixes: list[Fix] = field(default_factory=list)
    data: dict = field(default_factory=dict)

    @property
    def verdict(self) -> shared.Verdict:
        if self.level == "warning":
            return shared.Verdict.PASS
        unknown = self.code in UNDECIDED or self.data.get("verdict") == "unknown"
        return shared.Verdict.UNKNOWN if unknown else shared.Verdict.FAIL

    def to_shared(self, method: str) -> shared.Diagnostic:
        number = lambda key: self.data.get(key) if isinstance(self.data.get(key), (int, float)) else None
        at = f"{_near(self.spans[0].file)}:{self.spans[0].line}" if self.spans else ""
        fix = [*self.help, *(f.message for f in self.fixes)] or [self.data.get("fix") or HOW_TO_FIX[self.code]]
        return shared.Diagnostic(self.code, self.verdict, self.message, shared.Severity(self.level), number("value"),
                                 number("limit"), location=self.data.get("location"), method=method, source=at,
                                 fix="; ".join(fix))

    def render(self) -> str:
        out = [f"{self.level}[{self.code}]: {self.message}"]
        width = max((len(str(sp.line)) for sp in self.spans), default=1)
        pad = " " * width
        for sp in self.spans:
            out += [f"{pad}--> {_near(sp.file)}:{sp.line}", f"{pad} |", f"{sp.line:>{width}} | {sp.text}", f"{pad} |"]
        out += [f"{pad} = note: {n}" for n in self.notes]
        out += [f"{pad} = help: {h}" for h in self.help + [f.message for f in self.fixes]]
        return "\n".join(out)


@dataclass
class Result:
    name: str
    diagnostics: list[Diagnostic]
    proven: list[str]
    skipped: list[str]
    ran: list[tuple[str, str, list[Diagnostic]]] = field(default_factory=list)  # each check, its method and findings
    left_out: list[str] = field(default_factory=list)  # checks not run on request

    @property
    def ok(self) -> bool:
        return not any(d.level == "error" for d in self.diagnostics)

    def to_report(self) -> shared.Report:
        ran = self.ran or [("design", "static", self.diagnostics)]
        return shared.Report(self.name, tuple(shared.CheckRun(name, method, tuple(d.to_shared(method) for d in found))
                                              for name, method, found in ran), (*self.left_out, *self.skipped))

    def to_dict(self) -> dict:
        """The shared report, with source lines, fixes and proofs beside each finding."""
        out = self.to_report().to_dict()
        for entry, mine in zip(out["diagnostics"], self.diagnostics):
            entry.update({k: v for k, v in asdict(mine).items() if k != "message"})
        return {**out, "design": self.name, "ok": self.ok, "proven": self.proven}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    def __str__(self) -> str:
        blocks = [d.render() for d in self.diagnostics]
        errors = sum(d.level == "error" for d in self.diagnostics)
        tail = [f"proven: {p}" for p in self.proven] + [f"skipped until the errors are fixed: {s}" for s in self.skipped]
        tail.append(f"{self.name}: " + (f"{errors} error{'s' if errors != 1 else ''}" if errors else "all checks passed"))
        return "\n\n".join(blocks + ["\n".join(tail)])


@dataclass(eq=False)
class _Param:
    name: str
    default: float
    low: float
    high: float
    tol: float
    step: float
    dims: tuple
    span: Span
    var: object
    held: bool = False  # never offered as the thing to change


class Design:
    """Parameters, requirements, claims and measurements, checked in that order like compiler passes."""

    def __init__(self, name: str):
        self.name = name
        self._params: dict[str, _Param] = {}
        self._requires: list = []
        self._claims: list = []
        self._measures: list = []

    # Writing the design
    def param(self, name: str, value, *, min, max, tol=0, step=None, held=False) -> Expr:
        """A number you can change. tol is the plus-or-minus error of the made part.

        held marks a number that was given, such as a written dimension: no fix will suggest changing it.
        """
        if name in self._params:
            raise DesignError("D002", f"parameter `{name}` is defined twice")
        value = Expr.of(value)
        nums = [value._same(x, "compare").number() for x in (min, max)]
        tol = 0.0 if isinstance(tol, (int, float)) and tol == 0 else value._same(tol, "compare").number()
        step = (nums[1] - nums[0]) / 200 if step is None else value._same(step, "compare").number()
        if not nums[0] < nums[1] or step <= 0 or tol < 0:
            raise DesignError("D002", f"`{name}` needs min below max, a positive step and a tolerance of 0 or more")
        var = z3.Real(name)
        self._params[name] = _Param(name, value.number(), *nums, tol, step, value.dims, caller(), var, held)
        return self[name]

    def __getitem__(self, name: str) -> Expr:
        """A parameter, for writing limits on a design built elsewhere."""
        p = self._params[name]
        return Expr(p.var, lambda env: env[name], p.dims, frozenset([name]))

    def require(self, limit: Constraint, why: str) -> None:
        """A limit the design must meet, including anywhere inside the tolerances."""
        self._need_limit(limit)
        self._requires.append((limit, why, caller()))

    def prove(self, claim: Constraint, why: str) -> None:
        """A claim that must hold for every allowed design, not only the current one."""
        self._need_limit(claim)
        self._claims.append((claim, why, caller()))

    def measured(self, name: str, fn, *, unit: Expr, min=None, max=None, equals=None, within=None) -> None:
        """Measure real geometry. fn(p) returns a number in `unit`; p has every parameter in mm, g, s.

        equals compares the geometry with a formula, to within `within`.
        """
        limits = {k: unit._same(v, "compare") for k, v in (("min", min), ("max", max), ("equals", equals)) if v is not None}
        if not limits or (equals is not None) != (within is not None):
            raise DesignError("D002", "give min, max, or equals together with within")
        self._measures.append(Measurement(name, caller(), fn, unit, limits,
                                          None if within is None else unit._same(within, "compare")))

    def printable(self, name: str, part, *, printer, filament, **options) -> None:
        """Run printcheck on part(p)."""
        self._measures.append(PrintCheck(name, caller(), part, printer, filament, options))

    def moves(self, name: str, assembly, **options) -> None:
        """Check for clashes in motion. assembly(p) returns (parts, joints); options go to check_clashes."""
        self._measures.append(MotionCheck(name, caller(), assembly, options))

    def accessible(self, name: str, assembly) -> None:
        """Check tool and insertion access. assembly(p) returns the arguments of check_access, as a dict."""
        self._measures.append(AccessCheck(name, caller(), assembly))

    def sketch(self, name: str, sketch, params=None) -> None:
        """Check a sketchsolve sketch. params(p) returns the values for its named dimensions."""
        self._measures.append(SketchCheck(name, caller(), sketch, params))

    @staticmethod
    def _need_limit(x) -> None:
        if not isinstance(x, Constraint):
            raise DesignError("D002", "expected a limit such as `gap >= 5 * mm`")

    # Checking
    def values(self, **changes) -> dict:
        """Current values in mm, g, s, with any changes applied."""
        unknown = set(changes) - set(self._params)
        if unknown:
            raise ValueError(f"unknown parameter: {', '.join(sorted(unknown))}")
        return {n: float(changes.get(n, p.default)) for n, p in self._params.items()}

    def _box(self, solver, env: dict, *, ranges: bool = False) -> None:
        """Limit variables to env plus or minus tolerance. With ranges, those not held roam their whole range."""
        for p in self._params.values():
            free = ranges and not p.held
            lo, hi = (p.low, p.high) if free else (env[p.name] - p.tol, env[p.name] + p.tol)
            solver.add(p.var >= _exact(lo), p.var <= _exact(hi))

    def _env(self, model) -> dict:
        out = {}
        for p in self._params.values():
            v = model.eval(p.var, model_completion=True)
            v = v.approx(9) if z3.is_algebraic_value(v) else v
            out[p.name] = float(Fraction(v.numerator_as_long(), v.denominator_as_long()))
        return out

    def _say(self, env, names) -> str:
        return ", ".join(f"{n} = {show(env[n], self._params[n].dims)}" for n in self._params if n in names)

    def _breaks(self, limit, env):
        """(solver answer, values inside the tolerances that break the limit)."""
        solver = _solver()
        self._box(solver, env)
        solver.add(z3.Not(limit.term))
        answer = solver.check()
        return answer, self._env(solver.model()) if answer == z3.sat else None

    def _corners(self, env):
        toleranced = [p for p in self._params.values() if p.tol]
        for signs in itertools.product((-1, 1), repeat=min(len(toleranced), 6)):
            yield {**env, **{p.name: env[p.name] + sign * p.tol for p, sign in zip(toleranced, signs)}}

    def _held_help(self, names) -> list[str]:
        held = [f"`{n}`" for n in sorted(names) if self._params[n].held]
        if not held:
            return []
        are = "is" if len(held) == 1 else "are"
        return [f"{', '.join(held)} {are} held at the given value; change another value or the requirement"]

    def _fixes(self, limit, passing, env) -> list[Fix]:
        """The nearest single-parameter changes that meet this limit and keep the passing ones."""
        need = [limit, *passing]
        fixes = []
        for name in sorted(limit.params):
            p = self._params[name]
            if p.held:
                continue
            count = int(round((p.high - p.low) / p.step))
            grid = [round(p.low + i * p.step, 9) for i in range(min(count, 5000) + 1)]
            for v in sorted(grid, key=lambda v: abs(v - env[name])):
                trial = {**env, name: v}
                try:
                    if not all(c.holds(e) for e in self._corners(trial) for c in need):
                        continue
                except ZeroDivisionError:
                    continue
                if all(self._breaks(c, trial)[0] == z3.unsat for c in need):  # proven, not only sampled
                    fixes.append((abs(v - env[name]) / (p.high - p.low), name, v, p))
                    break
        out = []
        for _, name, v, p in sorted(fixes, key=lambda f: f[:2]):
            text = show(v, p.dims)
            number, _, unit = text.partition(" ")
            out.append(Fix(name, v, unit, f"change `{name}` from {show(env[name], p.dims)} to {text}"))
        return out

    def check(self, *, geometry: bool = True, **changes) -> Result:
        try:
            return self._check(geometry, changes)
        except ZeroDivisionError:
            env, spans = self.values(**changes), []
            for limit, _, span in [*self._requires, *self._claims]:
                try:
                    for e in (env, *self._corners(env)):
                        limit.holds(e)
                except ZeroDivisionError:
                    spans.append(span)
            return Result(self.name, [Diagnostic("D002", "error", "a formula divides by zero at these values or "
                                                 "within their tolerances", spans)], [], [])

    def _check(self, geometry: bool, changes: dict) -> Result:
        env = self.values(**changes)
        found: list[Diagnostic] = []
        proven: list[str] = []
        ran: list = []

        def done(name):  # what this pass found is everything since the last one finished
            ran.append((name, "proven", found[sum(len(r[2]) for r in ran):]))

        def stop():
            names = [m.name for m in self._measures]
            return Result(self.name, found, proven, names if geometry else [], ran, [] if geometry else names)

        # Pass 1: can the requirements be met at all?
        solver = _solver()
        self._box(solver, env, ranges=True)
        tags = {}
        for i, (limit, why, span) in enumerate(self._requires):
            tag = z3.Bool(f"requirement_{i}")
            tags[str(tag)] = i
            solver.assert_and_track(limit.term, tag)
        answer = solver.check()
        if answer == z3.unsat:
            core = sorted(tags[str(t)] for t in solver.unsat_core())
            for i in list(core):  # drop anything the conflict doesn't need
                rest = [j for j in core if j != i]
                trial = _solver()
                self._box(trial, env, ranges=True)
                trial.add(*[self._requires[j][0].term for j in rest])
                if trial.check() == z3.unsat:
                    core = rest
            rows = [self._requires[i] for i in core]
            names = frozenset().union(*(r[0].params for r in rows))
            ranges = ", ".join(f"{n} held at {show(env[n], p.dims)}" if p.held else f"{n} {show(p.low, p.dims)} to {show(p.high, p.dims)}"
                               for n, p in self._params.items() if n in names)
            message = "this requirement can never be met" if len(rows) == 1 else f"these {len(rows)} requirements conflict"
            help_ = self._held_help(names) or ["relax one of them, or widen a parameter's range"]
            found.append(Diagnostic("D010", "error", message, [r[2] for r in rows],
                                    [*(f"line {r[2].line}: {r[1]}" for r in rows), f"tried every value in: {ranges}"],
                                    help_))
            done("requirements")
            return stop()
        if answer == z3.unknown:
            found.append(Diagnostic("D031", "error", "couldn't decide whether the requirements can all be met"))

        # Pass 2: do the current values meet them, including tolerances?
        for p in self._params.values():
            if not p.low <= env[p.name] <= p.high:
                found.append(Diagnostic("D022", "error", f"`{p.name}` is {show(env[p.name], p.dims)}, outside its range of "
                                        f"{show(p.low, p.dims)} to {show(p.high, p.dims)}", [p.span]))
        results = [(limit, why, span, *self._breaks(limit, env)) for limit, why, span in self._requires]
        passing = [r[0] for r in results if r[3] == z3.unsat]
        for limit, why, span, answer, bad in results:
            if answer == z3.unsat:
                continue
            if answer == z3.unknown:
                found.append(Diagnostic("D031", "error", f"couldn't decide: {why}", [span]))
                continue
            exact = limit.holds(env)
            at = bad if exact else env
            left, right = limit.left.number(at), limit.right.number(at)
            dims = limit.left.dims
            notes = [f"needs {limit.op} {show(right, dims)}, but it is {show(left, dims)}"]
            if exact:
                notes.append(f"for example {self._say(bad, limit.params)}")
            fixes = self._fixes(limit, passing, env)
            help_ = [] if fixes else ["no single parameter fixes this without breaking another requirement; change two together"]
            help_ = self._held_help(limit.params) or help_
            found.append(Diagnostic("D021" if exact else "D020", "error",
                                    f"{why}: fails within tolerance" if exact else f"{why}: not met", [span], notes, help_, fixes,
                                    {"value": left, "limit": right, "op": limit.op}))

        done("requirements")

        # Pass 3: claims about every allowed design
        for claim, why, span in self._claims:
            solver = _solver()
            self._box(solver, env, ranges=True)
            solver.add(*[r[0].term for r in self._requires], z3.Not(claim.term))
            answer = solver.check()
            if answer == z3.unsat:
                proven.append(why)
            elif answer == z3.unknown:
                found.append(Diagnostic("D031", "error", f"couldn't decide: {why}", [span]))
            else:
                bad = self._env(solver.model())
                dims = claim.left.dims
                found.append(Diagnostic("D030", "error", f"{why}: not always true", [span], [
                    f"counterexample: {self._say(bad, claim.params)}",
                    f"there it is {show(claim.left.number(bad), dims)}, and needs {claim.op} {show(claim.right.number(bad), dims)}"],
                    ["add the missing `require`, or narrow a parameter's range"], data={"counterexample": bad}))
        done("claims")
        if any(d.level == "error" for d in found) or not geometry:
            return stop()

        # Pass 4: the real geometry
        for check in self._measures:
            ready = check.bound(env)
            try:
                mine = ready.run()
            except Exception as e:
                mine = [Diagnostic("D042", "error", f"{check.name}: {type(e).__name__}: {e}", [check.span])]
            found += mine
            ran.append((check.name, ready.method, mine))
        return Result(self.name, found, proven, [], ran)


class GeometryCheck:
    """A check on real geometry, with the shared `Check` interface: name, method and run().

    Each kind is a subclass. `bound` gives the copy that runs at one set of values.
    """
    method = "measured"

    def __init__(self, name: str, span: Span):
        self.name, self.span = name, span

    def bound(self, env: dict) -> "GeometryCheck":
        mine = copy.copy(self)
        mine.env = env
        return mine

    def run(self) -> list[Diagnostic]:
        raise NotImplementedError


class Measurement(GeometryCheck):
    def __init__(self, name, span, fn, unit, limits, within):
        super().__init__(name, span)
        self.fn, self.unit, self.limits, self.within = fn, unit, limits, within

    def run(self):
        env, name, unit = self.env, self.name, self.unit
        value = float(self.fn(SimpleNamespace(**env))) * unit.number()
        if not math.isfinite(value):
            raise ValueError(f"the measurement returned {value}, not a number that can be checked")
        out = []
        for kind, limit in self.limits.items():
            want = limit.number(env)
            if kind == "equals":
                if abs(value - want) > self.within.number(env):
                    out.append(Diagnostic("D041", "error", f"{name}: the geometry doesn't match the formula", [self.span],
                                          [f"geometry gives {show(value, unit.dims)}, the formula gives {show(want, unit.dims)}"],
                                          ["fix whichever is wrong before trusting the other checks"], data={"value": value, "limit": want}))
            elif (value < want) if kind == "min" else (value > want):
                out.append(Diagnostic("D040", "error", f"{name}: {'under' if kind == 'min' else 'over'} its limit", [self.span],
                                      [f"measured {show(value, unit.dims)}, {kind} is {show(want, unit.dims)}"],
                                      data={"value": value, "limit": want}))
        return out


class PrintCheck(GeometryCheck):
    def __init__(self, name, span, part, printer, filament, options):
        super().__init__(name, span)
        self.part, self.printer, self.filament, self.options = part, printer, filament, options

    def run(self):
        env = self.env
        from printcheck import check

        report = check(self.part(SimpleNamespace(**env)), self.printer, self.filament, **self.options)
        return [Diagnostic("D050", d.severity.value, f"{self.name}: {d.message}", [self.span],
                           [] if d.location is None else ["at ({:.1f}, {:.1f}, {:.1f}) mm".format(*d.location)],
                           data={"value": d.value, "limit": d.limit, "location": d.location, "verdict": d.verdict.value,
                                 "fix": d.fix})
                for d in report.to_report().diagnostics]


class MotionCheck(GeometryCheck):
    method = "conservative"  # or sampled, once a run finds a pair it could only sample

    def __init__(self, name, span, assembly, options):
        super().__init__(name, span)
        self.assembly, self.options = assembly, options

    def run(self):
        env = self.env
        from .clash import check_clashes

        report = check_clashes(*self.assembly(SimpleNamespace(**env)), **self.options)
        self.method = "sampled" if report.sampled else type(self).method
        found = [Diagnostic("D060", "error", f"{self.name}: {c}", [self.span], data=asdict(c)) for c in report.clashes]
        if report.sampled:
            pairs = ", ".join(f"{a}/{b}" for a, b in report.sampled)
            found.append(Diagnostic("D061", "warning", f"{self.name}: {pairs} checked at sampled poses only, "
                                    "so a clash could be missed", [self.span]))
        return found


class AccessCheck(GeometryCheck):
    method = "sampled"

    def __init__(self, name, span, assembly):
        super().__init__(name, span)
        self.assembly = assembly

    def run(self):
        env = self.env
        from .access import check_access

        report = check_access(**self.assembly(SimpleNamespace(**env)))
        return [Diagnostic(d.code, d.severity.value, f"{self.name}: {d.message}", [self.span],
                           data={"location": d.location, "verdict": d.verdict.value, "fix": d.fix})
                for d in report.diagnostics]


class SketchCheck(GeometryCheck):
    def __init__(self, name, span, sketch, params):
        super().__init__(name, span)
        self.sketch, self.params = sketch, params

    def run(self):
        env = self.env
        result = self.sketch.solve(**(self.params(SimpleNamespace(**env)) if self.params else {}))
        if result.ok:
            return []
        code = ("D073" if result.verdict == "unknown" else
                "D070" if result.conflicts else "D071" if result.dof else "D072")
        return [Diagnostic(code, "error", f"{self.name}: {result}", [self.span],
                           data={"conflicts": result.conflicts, "loose": result.loose, "dof": result.dof})]


def _exact(x: float):
    f = Fraction(str(round(x, 9)))
    return z3.Q(f.numerator, f.denominator)


def _solver():
    solver = z3.Solver()
    solver.set("timeout", TIMEOUT_MS)
    return solver
