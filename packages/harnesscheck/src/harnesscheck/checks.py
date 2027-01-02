"""The electrical checks. Each is one class with the shared Check interface."""
from __future__ import annotations

from cadcore.report import Diagnostic, Severity, Verdict

from .copper import SOURCE, ampacity
from .model import Connector, Fuse, Harness, Load, Supply, Wire
from .network import Circuit


def _fail(code, message, **more) -> Diagnostic:
    return Diagnostic(code, Verdict.FAIL, message, **more)


def _unknown(code, message, **more) -> Diagnostic:
    return Diagnostic(code, Verdict.UNKNOWN, message, **more)


def _warn(code, message, **more) -> Diagnostic:
    return Diagnostic(code, Verdict.PASS, message, severity=Severity.WARNING, **more)


def allowed(harness: Harness, wire: Wire) -> float | None:
    wires = sum(w.bundle == wire.bundle for w in harness.wires) if wire.bundle else 1
    return ampacity(wire.awg, harness.limit(wire) - harness.ambient, wires)


class _Electrical:
    def __init__(self, harness: Harness):
        self.harness = harness
        self.circuit = Circuit(harness)


class Connections(_Electrical):
    name, method = "connections", "static"

    def run(self):
        out = []
        series = self._series()
        if series:
            out.append(_unknown("W005", f"{' and '.join(series)} are in series, which isn't supported",
                                source=series[0], fix="model the pack as one Supply with the total voltage"))
        for load in self.harness.of_type(Load):
            if series:
                break
            if self.circuit.supply_for(load):
                continue
            if self.circuit.supply_for(load, reversed_=True):
                out.append(_fail("W004", f"{load.name} is wired backwards", source=load.name, fix="swap its two wires"))
            else:
                out.append(_fail("W001", f"{load.name} has no path to a supply from both + and -", source=load.name,
                                 fix="wire both pins back to the same supply"))
        for s in self.harness.of_type(Supply):
            if self.circuit.node((s.name, "-")) in self.circuit.reach((s.name, "+")):
                out.append(_fail("W002", f"wires join + and - of {s.name}: a short", source=s.name,
                                 fix="remove the wire that bridges them"))
        return out

    def _series(self) -> list[str]:
        supplies = self.harness.of_type(Supply)
        return next(([a.name, b.name] for a in supplies for b in supplies if a is not b
                     and self.circuit.node((b.name, "-")) in self.circuit.reach((a.name, "+"))), [])


class Voltages(_Electrical):
    name, method = "voltage", "conservative"  # every load at its peak, copper at its hottest

    def run(self):
        solution = self.circuit.solve(peak=True)
        out = []
        for load in self.circuit.powered():
            got = (solution.volts[self.circuit.node((load.name, "+"))]
                   - solution.volts[self.circuit.node((load.name, "-"))])
            low, high = load.voltage
            if got < low:
                out.append(_fail("W010", f"{load.name} gets {got:.2f} V at peak, below {low:g} V", value=got, limit=low,
                                 unit="V", source=load.name, fix="use thicker or shorter wire, or raise the supply"))
        # with nothing drawing, a load sees the whole supply
        for load in self.circuit.powered():
            volts = self.circuit.supply_for(load).voltage
            if volts > load.voltage[1]:
                out.append(_fail("W011", f"{load.name} can see {volts:g} V, above {load.voltage[1]:g} V", value=volts,
                                 limit=load.voltage[1], unit="V", source=load.name, fix="add a regulator"))
        for s in self.harness.of_type(Supply):
            if solution.drawn[s.name] > s.max_current:
                out.append(_fail("W012", f"{s.name} must give {solution.drawn[s.name]:.2f} A at peak",
                                 value=solution.drawn[s.name], limit=s.max_current, unit="A", source=s.name,
                                 fix="use a bigger supply"))
        return out


class Currents(_Electrical):
    name, method = "current", "conservative"

    def run(self):
        amps = self.circuit.solve(peak=False).amps
        out = []
        for wire in self.harness.wires:
            limit, got = allowed(self.harness, wire), abs(amps[wire.name])
            if got < 1e-9:
                continue
            if limit is None:
                out.append(_unknown("W021", f"{wire.name}: no rating for AWG {wire.awg} in this bundle", source=SOURCE,
                                    fix="use AWG 12 to 28 (even sizes) in bundles of up to 300"))
            elif got > limit:
                out.append(_fail("W020", f"{wire.name} carries {got:.2f} A; AWG {wire.awg} may carry {limit:.2f} A",
                                 value=got, limit=limit, unit="A", source=wire.name, fix="use a thicker wire"))
        for c in self.harness.of_type(Connector):
            for pin in c.pins:
                got = max((abs(amps[w.name]) for w in self.harness.wires if (c.name, pin) in w.ends), default=0)
                if got > c.rating:
                    out.append(_fail("W022", f"{c.name} pin {pin} carries {got:.2f} A", value=got, limit=c.rating,
                                     unit="A", source=c.name, fix="use a bigger connector or share the current"))
        return out


class Fuses(_Electrical):
    """A wire must stand the smallest fuse that limits a fault through it. Two kinds of fault are looked at:
    a short across a load, whose loop is its supply and return wires with the fuses in either, and a short
    further up the same lead, limited only by the fuses between the wire and the supply.
    """
    name, method = "fuses", "conservative"

    def run(self):
        amps = self.circuit.solve(peak=False).amps
        fuses, supplies = self.harness.of_type(Fuse), self.harness.of_type(Supply)
        out = []
        for fuse in fuses:
            through = self._through(fuse, amps)
            if through > fuse.rating:
                out.append(_fail("W030", f"{fuse.name} blows in normal use at {through:.2f} A", value=through,
                                 limit=fuse.rating, unit="A", source=fuse.name, fix="use a bigger fuse"))
        bare = Circuit(self.harness, opened=frozenset(f.name for f in fuses))
        bypassed = {f.name for f in fuses if bare.node((f.name, "in")) in bare.reach((f.name, "out"))}
        out += [_fail("W033", f"a wire goes around {name}", source=name,
                      fix="feed everything after the fuse from its out pin only") for name in sorted(bypassed)]
        upstream = self._upstream()
        too_big, unsure = {}, {}  # wire name: the worst (current let through, fuse names, limit)
        for wire, series, parallel in [*((w, guards, []) for w, guards in upstream), *self._loops()]:
            limit = allowed(self.harness, wire)
            series, parallel = ([f for f in group if f.name not in bypassed] for group in (series, parallel))
            if limit is None or not (series or parallel):
                continue
            lets = [(f.rating, f.name) for f in series]
            if parallel:  # side by side, so together they may pass the sum
                lets.append((sum(f.rating for f in parallel), " and ".join(f.name for f in parallel)))
            through, names = min(lets)
            if through <= limit:
                continue
            surely = min([f.rating for f in series] + ([max(f.rating for f in parallel)] if parallel else []))
            found = too_big if surely > limit else unsure
            if wire.name not in found or through > found[wire.name][0]:
                found[wire.name] = (through, names, limit)
        out += [_fail("W031", f"{wire} may carry {limit:.2f} A but {names} lets {through:g} A through", value=through,
                      limit=limit, unit="A", source=wire, fix="use a smaller fuse or a thicker wire")
                for wire, (through, names, limit) in too_big.items()]
        out += [_unknown("W034", f"{wire} may carry {limit:.2f} A and is fed through {names}, {through:g} A together",
                         value=through, limit=limit, unit="A", source=wire,
                         fix="size the wire for both fuses together, or use smaller ones")
                for wire, (through, names, limit) in unsure.items() if wire not in too_big]
        fused = {w.name for w, guards in upstream if guards}
        for s in supplies:
            live = bare.reach((s.name, "+"))
            for wire in self.harness.wires:
                limit = allowed(self.harness, wire)
                if wire.name not in fused and wire.ends[0] in live and limit is not None and s.max_current > limit:
                    out.append(_warn("W032", f"{wire.name} has no fuse, and {s.name} can push {s.max_current:g} A "
                                             "into a short", source=wire.name, fix=f"fuse it at {limit:.1f} A or less"))
        return out

    def _through(self, fuse: Fuse, amps: dict) -> float:
        """Current leaving the fuse's out pin."""
        return abs(sum(amps[w.name] * (1 if end == 0 else -1) for w in self.harness.wires
                       for end, pin in enumerate(w.ends) if pin == (fuse.name, "out")))

    def _upstream(self):
        """Each wire with the fuses between it and the supply, on its own lead."""
        terminals = [(s.name, p) for s in self.harness.of_type(Supply) for p in s.pins]
        cut = {}
        for fuse in self.harness.of_type(Fuse):
            opened = Circuit(self.harness, opened=frozenset({fuse.name}))
            cut[fuse] = (opened, set().union(*(opened.reach(t) for t in terminals)))
        return [(w, [f for f, (opened, live) in cut.items() if opened.node(w.ends[0]) not in live])
                for w in self.harness.wires]

    def _loops(self):
        """Each wire of each load's loop, with the fuses that loop must pass and those with a way round."""
        out = []
        for load in self.circuit.powered():
            amps = self.circuit.solve(peak=False, only=load).amps
            guards = [f for f in self.harness.of_type(Fuse) if self._through(f, amps) > 1e-9]
            opened = {f: Circuit(self.harness, opened=frozenset({f.name})) for f in guards}
            spare = {f: c.solve(peak=False, only=load).amps for f, c in opened.items() if c.supply_for(load)}
            for w in (w for w in self.harness.wires if abs(amps[w.name]) > 1e-9):
                # a fuse with a way round it still guards a wire that only it feeds
                shared = [f for f, without in spare.items() if abs(without[w.name]) > 1e-9]
                out.append((w, [f for f in guards if f not in shared], shared))
        return out
