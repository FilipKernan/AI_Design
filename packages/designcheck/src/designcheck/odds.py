"""How often parts made within their tolerances meet the requirements, after the normal check of the written sizes.

Every toleranced parameter is drawn at once, evenly across plus or minus its tolerance. `check` asks
whether any allowed part can fail; this asks how many do.
"""
from __future__ import annotations

import copy
import random
from dataclasses import replace

from cadcore.report import Diagnostic, Report, Verdict, run_checks

from .design import HOW_TO_FIX, Design

SAMPLES = 10_000
FEWEST = 100
NEED = 0.99


class OddsCheck:
    name, method = "tolerance odds", "sampled"  # the name gains the result once run

    def __init__(self, design: Design, samples: int, need: float, seed: int):
        self.design, self.samples, self.need, self.seed = design, samples, need, seed

    def run(self):
        design = self.design
        loose = [p for p in design._params.values() if p.tol]
        if not design._requires:
            return [self._unknown("there is no requirement to meet")]
        if not loose:
            return [self._unknown("no parameter has a tolerance, so every part is the same")]
        pick, start = random.Random(self.seed), design.values()
        failed, met = [0] * len(design._requires), 0
        for _ in range(self.samples):
            part = {**start, **{p.name: start[p.name] + pick.uniform(-p.tol, p.tol) for p in loose}}
            broke = [i for i, (limit, _, _) in enumerate(design._requires) if not limit.holds(part)]
            met += not broke
            for i in broke:
                failed[i] += 1
        share = met / self.samples
        self.name = f"tolerance odds: {share:.1%} of {self.samples} parts meet every requirement"
        if share >= self.need:
            return []
        count, (_, why, span) = max(zip(failed, design._requires), key=lambda item: item[0])
        return [Diagnostic("D092", Verdict.FAIL, f"only {share:.1%} of parts meet every requirement; most often "
                           f"it is '{why}' that fails ({count / self.samples:.1%})", value=share, limit=self.need,
                           method=self.method, source=f"{span.file}:{span.line}", fix=HOW_TO_FIX["D092"])]

    def _unknown(self, message):
        return Diagnostic("D093", Verdict.UNKNOWN, message, method=self.method, source=self.design.name,
                          fix=HOW_TO_FIX["D093"])


def odds(design: Design, samples: int = SAMPLES, need: float = NEED, seed: int = 0) -> Report:
    if samples < FEWEST:
        raise ValueError(f"use at least {FEWEST} samples, got {samples}")
    if not 0 < need <= 1:
        raise ValueError(f"the share of parts needed must be over 0 and at most 1, got {need}")
    # Everything else `check` asks, at the sizes as written. Parts that miss within tolerance are the odds' job.
    exact = copy.copy(design)
    exact._params = {name: replace(p, tol=0.0) for name, p in design._params.items()}
    written = exact.check().to_report()
    sampled = run_checks(design.name, [OddsCheck(design, samples, need, seed)])
    return Report(design.name, (*written.checks, *sampled.checks), written.skipped)
