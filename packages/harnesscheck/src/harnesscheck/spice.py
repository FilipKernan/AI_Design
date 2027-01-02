"""An outside check of our voltages: ngspice solves the same circuit, run as a separate program."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from cadcore.report import Diagnostic, Verdict

from .model import Harness, Supply
from .network import Circuit

TOLERANCE = 1e-3  # V


def netlist(circuit: Circuit, names: dict, peak: bool) -> str:
    lines = ["harnesscheck"]
    for k, (_, a, b, ohms) in enumerate(circuit.resistors):
        if a != b:
            lines.append(f"R{k} {names[a]} {names[b]} {ohms:.12g}")
    for k, s in enumerate(circuit.harness.of_type(Supply)):
        lines.append(f"V{k} {names[circuit.node((s.name, '+'))]} 0 DC {s.voltage:.12g}")
    for k, load in enumerate(circuit.powered()):
        a, b = (names[circuit.node((load.name, pin))] for pin in "+-")
        lines.append(f"I{k} {a} {b} DC {load.peak if peak else load.current:.12g}")
    wanted = " ".join(f"v({n})" for n in sorted(set(names.values()) - {"0"}))
    return "\n".join([*lines, ".control", "set numdgt=12", "op", f"print {wanted}", ".endc", ".end", ""])


def _run(program: str, text: str) -> dict[str, float]:
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "harness.cir").write_text(text, encoding="ascii")
        done = subprocess.run([program, "-b", "harness.cir"], cwd=folder, capture_output=True, text=True, timeout=60)
    return {name: float(value) for name, value in re.findall(r"^v\((n\d+)\) = (\S+)", done.stdout, re.M)}


class Ngspice:
    name, method = "ngspice", "static"

    def __init__(self, harness: Harness):
        self.circuit = Circuit(harness)

    def run(self) -> list[Diagnostic]:
        program = shutil.which("ngspice_con") or shutil.which("ngspice")  # ngspice_con prints on Windows
        if not program:
            return [Diagnostic("W041", Verdict.UNKNOWN, "ngspice isn't installed, so nothing outside this package "
                               "checked the voltages", fix="install ngspice, or ask to skip this check")]
        out = []
        for peak in (False, True):
            ours = self.circuit.solve(peak).volts
            ground = {self.circuit.node((s.name, "-")) for s in self.circuit.harness.of_type(Supply)}
            names = {node: "0" if node in ground else f"n{i}" for i, node in enumerate(sorted(ours), 1)}
            wires = [r for r in self.circuit.resistors if r[1] in ours]
            theirs = _run(program, netlist(self._only(wires), names, peak))
            for node, name in names.items():
                if name == "0":
                    continue
                if name not in theirs:
                    return [Diagnostic("W042", Verdict.UNKNOWN, "ngspice gave no answer for this circuit",
                                       fix="run the netlist through ngspice by hand to see why")]
                if abs(theirs[name] - ours[node]) > TOLERANCE:
                    pin = ".".join(node)
                    out.append(Diagnostic("W040", Verdict.FAIL, f"ngspice puts {pin} at {theirs[name]:.4f} V, we get "
                                          f"{ours[node]:.4f} V", value=theirs[name], limit=ours[node], unit="V",
                                          source=pin, fix="report this: one of the two solvers is wrong"))
        return out

    def _only(self, resistors) -> Circuit:
        """The same circuit without wires that no supply reaches, which would leave nodes floating."""
        trimmed = Circuit(self.circuit.harness)
        trimmed.resistors = resistors
        return trimmed
