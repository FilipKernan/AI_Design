"""Read back from G-code how much plastic goes where."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Use:
    by_type: dict[str, float]  # cm3 by the slicer's label: "Internal infill", "Perimeter", ...
    claimed: float             # cm3, the slicer's own total
    minutes: float | None = None

    @property
    def total(self) -> float:
        return sum(self.by_type.values())


def _comment(text: str, name: str) -> str | None:
    found = re.search(rf"^; {re.escape(name)} = (.+)$", text, re.M)
    return found[1].strip() if found else None


def read(text: str) -> Use:
    claimed, diameter = _comment(text, "filament used [cm3]"), _comment(text, "filament_diameter")
    if claimed is None or diameter is None:
        raise ValueError("the G-code has no filament total from the slicer to compare with")
    area = math.pi * float(diameter.split(",")[0]) ** 2 / 4  # mm2
    lengths: dict[str, float] = {}
    kind, relative, position, pulled_back, orca = "Other", False, 0.0, 0.0, False
    load_line = 0.0  # mm the printer's start code lays along the bed
    for line in text.splitlines():
        if line.startswith((";TYPE:", "; FEATURE:")):  # PrusaSlicer, and the Orca family
            kind = line.split(":", 1)[1].strip()
            orca = orca or line.startswith("; FEATURE:")
            continue
        code = line.split(";", 1)[0].split()
        if not code:
            continue
        e = next((float(word[1:]) for word in code[1:] if word[0] == "E" and len(word) > 1), None)  # "G28 E" names an axis
        if code[0] in ("M82", "M83"):
            relative = code[0] == "M83"
        elif code[0] == "G92" and e is not None:
            position = e
        elif code[0] in ("G0", "G1", "G2", "G3") and e is not None:
            moved = e if relative else e - position
            position = e
            if moved < 0:
                pulled_back -= moved
                continue
            undone = min(moved, pulled_back)  # pushing a retraction back lays nothing down
            pulled_back -= undone
            lengths[kind] = lengths.get(kind, 0.0) + moved - undone
            if kind == "Custom" and any(word[0] in "XY" for word in code[1:]):
                load_line += moved - undone
    if orca:  # the printer's own start code (purge lines) isn't part of the slicer's total
        lengths.pop("Custom", None)
    days_to_minutes = {"d": 1440, "h": 60, "m": 1, "s": 1 / 60}
    time = _comment(text, "estimated printing time (normal mode)")
    minutes = time and sum(int(n) * days_to_minutes[u] for n, u in re.findall(r"(\d+)([dhms])", time))
    total = float(claimed)
    if orca:  # its total counts that line too; millimetres are rounded far less than cm3
        length = _comment(text, "filament used [mm]")
        total = ((float(length.split(",")[0]) if length else total * 1000 / area) - load_line) * area / 1000
    return Use({k: mm * area / 1000 for k, mm in lengths.items() if mm}, total, minutes)
