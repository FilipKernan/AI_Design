"""The one report shape: three verdicts, one diagnostic, one meaning for exit codes."""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Iterable, Protocol

METHODS = ("proven", "conservative", "sampled", "static", "measured")


class Verdict(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"


def worst(verdicts: Iterable[Verdict]) -> Verdict:
    """fail beats unknown, which beats pass."""
    found = set(verdicts)
    return next((v for v in (Verdict.FAIL, Verdict.UNKNOWN) if v in found), Verdict.PASS)


@dataclass(frozen=True)
class Diagnostic:
    code: str
    verdict: Verdict
    message: str
    severity: Severity = Severity.ERROR
    value: float | None = None
    limit: float | None = None
    unit: str = ""
    location: tuple[float, float, float] | None = None  # mm
    method: str = ""
    source: str = ""  # where it comes from: a file and line, a part, a profile
    fix: str = ""

    def __post_init__(self):
        if (self.severity == Severity.WARNING) != (self.verdict == Verdict.PASS):
            raise ValueError(f"{self.code}: a warning is a pass, and an error is a fail or unknown")
        for name in ("value", "limit"):
            number = getattr(self, name)
            if number is not None and not math.isfinite(number) and self.verdict != Verdict.UNKNOWN:
                raise ValueError(f"{self.code}: a non-finite {name} can only be unknown")

    def __str__(self) -> str:
        at = "" if self.location is None else " at (" + ", ".join(f"{v:.1f}" for v in self.location) + ")"
        where = f"\n    in: {self.source}" if self.source else ""
        fix = f"\n    fix: {self.fix}" if self.fix else ""
        return f"{self.severity.value}[{self.code}]: {self.message}{at}{where}{fix}"


@dataclass(frozen=True)
class CheckRun:
    """One check that ran, how it was decided, and what it found."""
    name: str
    method: str
    diagnostics: tuple[Diagnostic, ...] = ()

    def __post_init__(self):
        if self.method not in METHODS:
            raise ValueError(f"unknown method {self.method!r}; use one of {', '.join(METHODS)}")

    @property
    def verdict(self) -> Verdict:
        return worst(d.verdict for d in self.diagnostics)


@dataclass(frozen=True)
class Report:
    subject: str
    checks: tuple[CheckRun, ...] = ()
    skipped: tuple[str, ...] = ()  # left out on request

    @property
    def diagnostics(self) -> list[Diagnostic]:
        return [d for c in self.checks for d in c.diagnostics]

    @property
    def verdict(self) -> Verdict:
        return worst(c.verdict for c in self.checks)

    @property
    def ok(self) -> bool:
        return self.verdict == Verdict.PASS

    @property
    def exit_code(self) -> int:
        """0 pass, 1 fail, 2 unknown."""
        return {Verdict.PASS: 0, Verdict.FAIL: 1, Verdict.UNKNOWN: 2}[self.verdict]

    def to_dict(self) -> dict:
        return {"subject": self.subject, "verdict": self.verdict.value, "ok": self.ok,
                "checks": [{"name": c.name, "method": c.method, "verdict": c.verdict.value} for c in self.checks],
                "diagnostics": [asdict(d) for d in self.diagnostics], "skipped": list(self.skipped)}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    def __str__(self) -> str:
        lines = [str(d) for d in self.diagnostics]
        lines += [f"{c.name} ({c.method}): {c.verdict.value}" for c in self.checks]
        lines += [f"skipped: {name}" for name in self.skipped]
        return "\n".join([*lines, f"{self.subject}: {self.verdict.value}"])


class Check(Protocol):
    """Every check has a name, a method, and a run. Adding a check adds a class."""
    name: str
    method: str

    def run(self) -> list[Diagnostic]: ...


def run_checks(subject: str, checks: Iterable[Check], skipped: Iterable[str] = ()) -> Report:
    runs = []
    for check in checks:
        try:
            found = check.run()
        except Exception as e:  # a check that broke has decided nothing
            found = [Diagnostic("C001", Verdict.UNKNOWN, f"{check.name} couldn't run: {type(e).__name__}: {e}",
                                fix="fix the error above, then run the check again")]
        runs.append(CheckRun(check.name, check.method, tuple(found)))
    return Report(subject, tuple(runs), tuple(skipped))
