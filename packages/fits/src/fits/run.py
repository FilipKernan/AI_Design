"""What the command line and MCP both do, so they can't differ."""
from __future__ import annotations

from cadcore.profiles import ALIASES
from cadcore.report import CheckRun, Diagnostic, Report, Verdict

from .calibrate import learn
from .coupon import load_config, printers, write_coupons
from .sizing import FitError, drawn_size, load_calibration

FAILURES = (ValueError, OSError)


def printer_name(name: str) -> str:
    """The short name fits uses, such as p1p, from that or the profile's full name."""
    name = {full: short for short, full in ALIASES.items()}.get(name, name)
    if name not in printers():
        raise ValueError(f"unknown printer {name!r}; use one of {', '.join(printers())}")
    return name


def coupons(printer: str, filament: str, config: str, out: str) -> dict:
    return {"files": [str(f) for f in write_coupons(load_config(config), printer_name(printer), filament, out)]}


def learned(sheets: list, out: str) -> dict:
    return {"files": [str(f) for f in learn(sheets, out)]}


def sized(part: float, fit: str, printer: str, filament: str, kind: str, direction: str, calibration: str) -> dict:
    found = load_calibration(printer_name(printer), filament, calibration)
    return drawn_size(part, fit, kind, direction, found).as_dict()


def refusal(command: str, err: Exception) -> Report:
    """A refused fit is a fail. Anything else means the command couldn't run, which is unknown."""
    if isinstance(err, FitError):
        found = Diagnostic("F001", Verdict.FAIL, str(err), method="measured", source="calibration",
                           fix="print and measure a coupon that covers this size, or choose a looser fit")
    else:
        found = Diagnostic("F002", Verdict.UNKNOWN, str(err), method="static", source="input",
                           fix="correct the file or value named, then run the command again")
    return Report(f"fits {command}", (CheckRun("fit", found.method, (found,)),))
