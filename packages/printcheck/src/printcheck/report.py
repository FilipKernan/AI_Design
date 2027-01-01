from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from cadcore.report import CheckRun, Report

@dataclass
class Issue:
    severity: str  # "error" = will not print as designed, "warning" = needs a look
    check: str
    message: str
    value: float | None = None
    limit: float | None = None
    unit: str = ""
    location: tuple[float, float, float] | None = None  # mm, in the part's own coordinates


@dataclass
class PrintReport:
    printer: str
    filament: str
    nozzle_diameter: float
    layer_height: float
    size: tuple[float, float, float]  # mm
    solid_mass_g: float  # mass at 100% infill: an upper limit
    bed_fit: bool | None  # None when it could not be measured, like the areas
    overhang_area: float | None  # mm2
    min_wall: float | None  # mm, thinnest upright wall
    min_floor: float | None  # mm, thinnest horizontal layer of material
    bridge_area: float | None = 0.0  # mm2 of overhang short enough to bridge, not in overhang_area
    better_rotation: tuple[float, float, float] | None = None  # deg about X, Y, Z in fixed axes
    slice: dict | None = None  # slicer results, when asked for
    skipped: tuple[str, ...] = ()  # checks left out on request
    checks: tuple[CheckRun, ...] = ()  # each check that ran and what it found

    @property
    def issues(self) -> list[Issue]:
        """Every finding as a flat list, errors first."""
        found = [Issue(d.severity.value, run.name, d.message.removeprefix(f"{run.name}: "), d.value, d.limit, d.unit,
                       d.location)
                 for run in self.checks for d in run.diagnostics]
        return sorted(found, key=lambda i: i.severity != "error")

    @property
    def ok(self) -> bool:
        """True when there are no errors. Warnings may remain."""
        return not any(i.severity == "error" for i in self.issues)

    def to_report(self) -> Report:
        return Report(f"{self.printer}, {self.filament}", self.checks, self.skipped)

    def to_dict(self) -> dict:
        """The shared report, with the measurements beside it."""
        measured = {k: v for k, v in asdict(self).items() if k not in ("checks", "skipped")}
        return {**measured, **self.to_report().to_dict()}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    def __str__(self) -> str:
        mm = lambda v: "n/a" if v is None else f"{v:.2f} mm"
        mm2 = lambda v: "n/a" if v is None else f"{v:.1f} mm2"
        lines = [
            f"{self.to_report().verdict.value.upper()}  {self.printer}, {self.filament}, "
            f"{self.nozzle_diameter:g} mm nozzle, {self.layer_height:g} mm layers",
            f"  size      {' x '.join(f'{v:.1f}' for v in self.size)} mm (fits: {'n/a' if self.bed_fit is None else 'yes' if self.bed_fit else 'no'})",
            f"  overhang  {mm2(self.overhang_area)}, plus {mm2(self.bridge_area)} that can bridge",
            f"  wall      {mm(self.min_wall)}",
            f"  floor     {mm(self.min_floor)}",
            f"  mass      {self.solid_mass_g:.1f} g at 100% infill",
        ]
        if self.slice:
            t = self.slice["time_min"]
            lines.append(f"  sliced    {self.slice['filament_g']:.1f} g filament, {self.slice['support_g']:.1f} g of it support"
                         + (f", {t:.0f} min" if t is not None else ""))
        for i in self.issues:
            at = "" if i.location is None else " at (" + ", ".join(f"{v:.1f}" for v in i.location) + ")"
            lines.append(f"  [{i.severity}] {i.check}: {i.message}{at}")
        return "\n".join(lines)
