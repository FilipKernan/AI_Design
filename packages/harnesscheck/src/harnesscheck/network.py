"""The wiring as a DC circuit: which pins are joined, and what the voltages and currents are."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .copper import resistance
from .model import Fuse, Harness, Load, Supply

Pin = tuple[str, str]


class Circuit:
    """Nodes are pins, with each fuse's two pins as one. Wires are resistors at their temperature limit."""

    def __init__(self, harness: Harness, opened: frozenset[str] = frozenset()):
        self.harness = harness
        self._same = {(f.name, "out"): (f.name, "in") for f in harness.of_type(Fuse) if f.name not in opened}
        self.resistors = [(w, self.node(w.ends[0]), self.node(w.ends[1]),
                           resistance(w.awg, w.length, harness.limit(w))) for w in harness.wires]
        self._next: dict = {}
        for _, a, b, _ in self.resistors:
            self._next.setdefault(a, set()).add(b)
            self._next.setdefault(b, set()).add(a)

    def node(self, pin: Pin) -> Pin:
        return self._same.get(pin, pin)

    def reach(self, start: Pin) -> set[Pin]:
        """Nodes joined to `start` by wires and closed fuses."""
        seen, todo = set(), [self.node(start)]
        while todo:
            at = todo.pop()
            if at not in seen:
                seen.add(at)
                todo.extend(self._next.get(at, ()))
        return seen

    def supply_for(self, load: Load, reversed_: bool = False) -> Supply | None:
        pins = ("-", "+") if reversed_ else ("+", "-")
        plus, minus = (self.reach((load.name, pin)) for pin in pins)
        return next((s for s in self.harness.of_type(Supply)
                     if self.node((s.name, "+")) in plus and self.node((s.name, "-")) in minus), None)

    def powered(self) -> list[Load]:
        return [l for l in self.harness.of_type(Load) if self.supply_for(l)]

    def grounds(self) -> set[Pin]:
        """The 0 V nodes: one supply's - in each set of supplies that wires join."""
        supplies = self.harness.of_type(Supply)
        found, done = set(), set()
        for first in supplies:
            start = self.node((first.name, "-"))
            if start in done:
                continue
            found.add(start)
            joined = self.reach(start)
            while more := [s for s in supplies if any(self.node((s.name, p)) in joined for p in s.pins)
                           and not all(self.node((s.name, p)) in joined for p in s.pins)]:
                for s in more:
                    for p in s.pins:
                        joined |= self.reach((s.name, p))
            done |= joined
        return found

    def solve(self, peak: bool, only: Load | None = None) -> "Solution":
        """Modified nodal analysis, with every load (or `only` one) drawing its current."""
        supplies = self.harness.of_type(Supply)
        ground = self.grounds()
        live = set().union(*(self.reach((s.name, p)) for s in supplies for p in s.pins), set())
        nodes = sorted(live - ground)
        index = {n: i for i, n in enumerate(nodes)}
        size = len(nodes) + len(supplies)
        matrix, right = np.zeros((size, size)), np.zeros(size)
        for _, a, b, ohms in self.resistors:
            if a not in live or a == b:
                continue
            for x, y in ((a, b), (b, a)):
                if x in index:
                    matrix[index[x], index[x]] += 1 / ohms
                    if y in index:
                        matrix[index[x], index[y]] -= 1 / ohms
        for load in self.powered() if only is None else [only]:
            amps = load.peak if peak else load.current
            for pin, sign in (("+", -1), ("-", 1)):
                node = self.node((load.name, pin))
                if node in index:
                    right[index[node]] += sign * amps
        for k, supply in enumerate(supplies, len(nodes)):
            for pin, sign in (("+", 1), ("-", -1)):
                node = self.node((supply.name, pin))
                if node in index:
                    matrix[index[node], k] = matrix[k, index[node]] = sign
            right[k] = supply.voltage
        found = np.linalg.solve(matrix, right)
        volts = {n: 0.0 for n in ground}
        volts.update({n: float(found[i]) for n, i in index.items()})
        amps = {w.name: (volts[a] - volts[b]) / ohms if a in volts and b in volts else 0.0
                for w, a, b, ohms in self.resistors}
        drawn = {s.name: -float(found[len(nodes) + k]) for k, s in enumerate(supplies)}
        return Solution(volts, amps, drawn)


@dataclass(frozen=True)
class Solution:
    volts: dict   # node: V
    amps: dict    # wire name: A, from a to b
    drawn: dict   # supply name: A
