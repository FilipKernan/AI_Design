"""Confirmed values become named design parameters. Nothing is built while one is open."""
from __future__ import annotations

import designcheck
from cadcore.report import Report
from designcheck import Design

from .brief import Brief


class NotReady(ValueError):
    def __init__(self, report: Report):
        super().__init__("\n".join(["the brief has open values:", *map(str, report.diagnostics)]))
        self.report = report


def build(brief: Brief) -> Design:
    """A Design with one parameter per value. Add the CAD and its requirements to it."""
    report = brief.report()
    if not report.ok:
        raise NotReady(report)
    design = Design(brief.part)
    for v in brief.values:
        unit = getattr(designcheck, v.unit)
        low, high = v.limits
        # A dimension you wrote or confirmed stays put unless you gave it a range.
        design.param(v.name, v.number * unit, min=low * unit, max=high * unit, held=v.min is None and v.max is None)
    return design
