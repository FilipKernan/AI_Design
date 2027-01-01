"""Build a design at other sizes than the ones written: its range limits and random points.

CAD often breaks away from the size it was drawn at, with a failed fillet or a hole through an edge.
Only sizes that meet the requirements are built. Passing is a sample, not a proof.
"""
from __future__ import annotations

import itertools
import random as rng

from cadcore.report import Diagnostic, Report, Verdict, run_checks

from .design import Design

CORNERS = 32  # most corners of the ranges to build; with more parameters, a random choice of them
RANDOM = 10


def sizes(design: Design, random: int = RANDOM, seed: int = 0) -> list[dict]:
    """Each parameter alone at its limits, the corners of the ranges, then random sizes. Held ones stay put."""
    pick = rng.Random(seed)
    start = design.values()
    free = [p for p in design._params.values() if not p.held]
    ends = [(p.low, p.high) for p in free]
    out = [{**start, p.name: end} for p, both in zip(free, ends) for end in both]
    if 2 ** len(free) <= CORNERS:
        corners = itertools.product(*ends)
    else:
        corners = ([pick.choice(both) for both in ends] for _ in range(CORNERS))
    out += [{**start, **dict(zip((p.name for p in free), corner))} for corner in corners]
    out += [{**start, **{p.name: round(pick.uniform(p.low, p.high), 3) for p in free}} for _ in range(random)]
    return list({tuple(env.values()): env for env in out}.values())


def _meets(design: Design, env: dict) -> bool:
    try:
        return all(limit.holds(env) for limit, _, _ in design._requires)
    except ZeroDivisionError:
        return False


class SweepCheck:
    name, method = "sweep", "sampled"

    def __init__(self, design: Design, random: int, seed: int):
        self.design, self.random, self.seed = design, random, seed

    def run(self):
        design = self.design
        if not design._measures:
            return [self._unknown("there is no geometry to build", "add a `measured`, `printable` or `moves` check")]
        envs = [env for env in sizes(design, self.random, self.seed) if _meets(design, env)]
        if not envs:
            return [self._unknown("no size tried meets the requirements", "relax a requirement or widen a range")]
        broken = {}  # (check, code): the first size it went wrong at, what it said, and how many sizes
        for env in envs:
            for check in design._measures:
                try:
                    found = [d for d in check.bound(env).run() if d.level == "error"]
                    code, why = "D081", found[0].message if found else ""
                except Exception as e:
                    found, code, why = [e], "D080", f"{check.name}: {type(e).__name__}: {e}"
                if found:
                    first = broken.setdefault((check.name, code), [env, why, 0])
                    first[2] += 1
        out = []
        for (name, code), (env, why, count) in broken.items():
            at = design._say(env, set(env))
            out.append(Diagnostic(code, Verdict.FAIL, f"at {at}: {why} ({count} of {len(envs)} sizes)", value=count,
                                  limit=0, method=self.method, source=name,
                                  fix="build the part at that size and fix the geometry, or narrow the range"))
        return out

    def _unknown(self, message, fix):
        return Diagnostic("D082", Verdict.UNKNOWN, message, method=self.method, source=self.design.name, fix=fix)


def sweep(design: Design, random: int = RANDOM, seed: int = 0) -> Report:
    if random < 0:
        raise ValueError(f"random sizes must be 0 or more, not {random}")
    return run_checks(design.name, [SweepCheck(design, random, seed)])
