"""What was read from a part's drawings: every value marked read, guessed, conflicting, missing or confirmed."""
from __future__ import annotations

import keyword
import math
from dataclasses import dataclass, replace
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from cadcore.report import Diagnostic, Report, Severity, Verdict, run_checks
from cadcore.units import UNITS

KINDS = ("written", "pixels")  # written on a drawing or in the description, or measured from the picture


def _keys(what: str, data, allowed: set, needed: set) -> None:
    if not isinstance(data, dict):
        raise ValueError(f"{what} must be a set of `key: value` lines")
    if extra := set(data) - allowed:
        raise ValueError(f"{what} has an unknown key: {', '.join(sorted(map(str, extra)))}")
    if lacking := needed - set(data):
        raise ValueError(f"{what} needs: {', '.join(sorted(lacking))}")


def _size(what: str, number) -> float:
    if isinstance(number, bool) or not isinstance(number, (int, float)) or not 0 < number < 1e12:
        raise ValueError(f"{what} is {str(number)[:20]}; give a number above 0 and below 1e12")
    return float(number)


def _read(path: str | Path):
    """The file as round-trip YAML, which keeps your comments and layout."""
    try:
        return YAML().load(Path(path).read_text(encoding="utf-8"))
    except YAMLError as e:
        raise ValueError(f"{path} isn't valid YAML: {e}") from e


def confirm_in_file(path: str | Path, name: str, number: float) -> None:
    """Write one confirmation into the file, leaving the rest as you wrote it. Nothing is written if refused."""
    data = _read(path)
    Brief.from_dict(data).confirm(name, number)
    next(row for row in data["values"] if row["name"] == name)["confirmed"] = number
    Brief.from_dict(data)
    yaml = YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)
    with Path(path).open("w", encoding="utf-8") as f:
        yaml.dump(data, f)


@dataclass(frozen=True)
class Reading:
    value: float
    kind: str
    view: str

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"unknown kind {self.kind!r}; use one of {', '.join(KINDS)}")


@dataclass(frozen=True)
class Value:
    name: str
    readings: tuple[Reading, ...] = ()
    unit: str = "mm"
    min: float | None = None  # range the design may later change it within
    max: float | None = None
    confirmed: float | None = None
    scaled: bool = False  # the brief has a written dimension, so pixels can be sized

    def __post_init__(self):
        if not (isinstance(self.name, str) and self.name.isidentifier() and not keyword.iskeyword(self.name)):
            raise ValueError(f"{self.name!r} can't be a name; use letters, digits and underscores, not starting with a digit, and not a Python word")
        if not isinstance(self.unit, str) or self.unit not in UNITS:
            raise ValueError(f"{self.name}: unknown unit {self.unit!r}; use one of {', '.join(UNITS)}")
        for number in [r.value for r in self.readings] + [v for v in (self.min, self.max, self.confirmed) if v is not None]:
            _size(self.name, number)
        low, high = self.limits
        if self.min is not None and self.max is not None and not low < high:
            raise ValueError(f"{self.name}: min must be below max; leave them out to hold the value")
        if self.number is not None and not low <= self.number <= high:
            raise ValueError(f"{self.name}: {self.number:g} is outside its range of {low:g} to {high:g}")

    @property
    def _candidates(self) -> tuple[Reading, ...]:
        """Written dimensions always win; pixels count only without one, and only with something to scale by."""
        written = tuple(r for r in self.readings if r.kind == "written")
        return written or (self.readings if self.scaled else ())

    @property
    def status(self) -> str:
        if self.confirmed is not None:
            return "confirmed"
        found = self._candidates
        if not found:
            return "missing"
        if any(not math.isclose(r.value, found[0].value, abs_tol=1e-9) for r in found):
            return "conflicting"
        return "read" if found[0].kind == "written" else "guessed"

    @property
    def number(self) -> float | None:
        if self.confirmed is not None:
            return self.confirmed
        return self._candidates[0].value if self.status in ("read", "guessed") else None

    @property
    def limits(self) -> tuple[float, float]:
        known = [self.number] if self.number is not None else [r.value for r in self.readings]
        low = self.min if self.min is not None else 0.5 * min(known, default=1)
        high = self.max if self.max is not None else 1.5 * max(known, default=1)
        return low, high

    def said(self) -> str:
        return ", ".join(f"{r.value:g} {self.unit} in {r.view}" for r in self.readings) or "nothing"


class _ValueCheck:
    """One way a value can be open. Each is a `Check`: a name, a method and a run."""
    name = code = status = ""
    method = "static"
    verdict = Verdict.FAIL

    def __init__(self, values: tuple[Value, ...]):
        self.values = values

    def say(self, v: Value) -> tuple[str, str]:
        """(message, fix)."""
        raise NotImplementedError

    def run(self) -> list[Diagnostic]:
        severity = Severity.WARNING if self.verdict == Verdict.PASS else Severity.ERROR
        out = []
        for v in self.values:
            if v.status == self.status:
                message, fix = self.say(v)
                out.append(Diagnostic(self.code, self.verdict, message, severity, method=self.method,
                                      source=v.name, fix=fix))
        return out


class ConflictCheck(_ValueCheck):
    name, code, status = "conflicts", "I001", "conflicting"

    def say(self, v):
        return f"{v.name}: the views disagree: {v.said()}", f"confirm which is right: drawbrief confirm <brief> {v.name} <number>"


class MissingCheck(_ValueCheck):
    name, code, status, verdict = "missing", "I002", "missing", Verdict.UNKNOWN

    def say(self, v):
        why = "only pixel sizes, and no written dimension gives the scale" if v.readings else "nothing gives it"
        return f"{v.name}: missing, {why}", f"measure it, then: drawbrief confirm <brief> {v.name} <number>"


class GuessCheck(_ValueCheck):
    name, code, status, verdict = "guesses", "I003", "guessed", Verdict.UNKNOWN

    def say(self, v):
        return (f"{v.name}: {v.number:g} {v.unit} is a guess measured from pixels",
                f"check it, then: drawbrief confirm <brief> {v.name} <number>")


CHECKS = (ConflictCheck, MissingCheck, GuessCheck)


@dataclass(frozen=True)
class Brief:
    part: str
    values: tuple[Value, ...]

    def __post_init__(self):
        names = [v.name for v in self.values]
        if twice := sorted({n for n in names if names.count(n) > 1}):
            raise ValueError(f"given twice: {', '.join(twice)}")

    @classmethod
    def from_dict(cls, data) -> Brief:
        _keys("the brief", data, {"part", "values"}, {"part", "values"})
        if not isinstance(data["values"], list) or not data["values"]:
            raise ValueError("the brief needs a list of values")
        if not isinstance(data["part"], str) or not data["part"].strip():
            raise ValueError("the brief needs the part's name: `part: <name>`")
        rows = []
        for row in data["values"]:
            _keys("a value", row, {"name", "readings", "unit", "min", "max", "confirmed"}, {"name"})
            readings = []
            given = row.get("readings")
            if given is not None and not isinstance(given, list):
                raise ValueError(f"{row['name']}: readings must be a list")
            for reading in given or []:
                _keys(f"a reading of {row['name']}", reading, {"value", "kind", "view"}, {"value", "kind", "view"})
                readings.append(reading)
            rows.append((row, readings))
        scaled = any(r["kind"] == "written" for _, readings in rows for r in readings)
        return cls(data["part"], tuple(
            Value(row["name"], tuple(Reading(_size(row["name"], r["value"]), r["kind"], str(r["view"])) for r in readings),
                  row.get("unit", "mm"), row.get("min"), row.get("max"), row.get("confirmed"), scaled)
            for row, readings in rows))

    def to_dict(self) -> dict:
        rows = []
        for v in self.values:
            row = {"name": v.name, "unit": v.unit,
                   "readings": [{"value": r.value, "kind": r.kind, "view": r.view} for r in v.readings]}
            row.update({k: getattr(v, k) for k in ("min", "max", "confirmed") if getattr(v, k) is not None})
            rows.append(row)
        return {"part": self.part, "values": rows}

    @classmethod
    def load(cls, path: str | Path) -> Brief:
        return cls.from_dict(_read(path))

    def save(self, path: str | Path) -> None:
        with Path(path).open("w", encoding="utf-8") as f:
            YAML().dump(self.to_dict(), f)

    def confirm(self, name: str, number: float) -> Brief:
        """A new brief with one value settled by you."""
        if name not in [v.name for v in self.values]:
            raise ValueError(f"the brief has no value called {name!r}; it has {', '.join(v.name for v in self.values)}")
        number = _size(name, number)
        return replace(self, values=tuple(replace(v, confirmed=number) if v.name == name else v for v in self.values))

    def report(self) -> Report:
        return run_checks(self.part, [cls(self.values) for cls in CHECKS])
