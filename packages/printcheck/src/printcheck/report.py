from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from cadcore.report import CheckRun, Diagnostic, Report, Severity, Verdict

# check name: (code, method, how to fix)
CHECKS = {
    "filament": ("P001", "static", "choose a filament this printer can heat, or another printer"),
    "layer_height": ("P002", "static", "use a layer height of 80% of the nozzle width or less"),
    "mesh": ("P003", "measured", "close the holes and point every face outwards, then export again"),
    "bed_fit": ("P004", "measured", "make the part smaller, split it, or use a bigger printer"),
    "overhang": ("P005", "measured", "turn the part, chamfer the underside, or print with support"),
    "orientation": ("P006", "measured", "turn the part as suggested, after checking layer direction against the load"),
    "min_wall": ("P007", "measured", "thicken the wall, or use a narrower nozzle"),
    "min_floor": ("P008", "measured", "thicken the floor, or use thinner layers"),
}
NEEDS_A_SOUND_MESH = ("min_wall", "min_floor")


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
    bed_fit: bool
    overhang_area: float  # mm2
    min_wall: float | None  # mm, thinnest upright wall
    min_floor: float | None  # mm, thinnest horizontal layer of material
    issues: list[Issue] = field(default_factory=list)
    bridge_area: float = 0.0  # mm2 of overhang short enough to bridge, not in overhang_area
    better_rotation: tuple[float, float, float] | None = None  # deg about X, Y, Z in fixed axes
    slice: dict | None = None  # slicer results, when asked for
    skipped: tuple[str, ...] = ()  # checks left out on request

    @property
    def ok(self) -> bool:
        """True when there are no errors. Warnings may remain."""
        return not any(i.severity == "error" for i in self.issues)

    def to_report(self) -> Report:
        broken = any(i.check == "mesh" and i.severity == "error" for i in self.issues)
        runs = []
        for name, (code, method, fix) in CHECKS.items():
            if name in self.skipped:
                continue
            found = [Diagnostic(code, Verdict.FAIL if i.severity == "error" else Verdict.PASS,
                                f"{name}: {i.message}", Severity(i.severity), i.value, i.limit, i.unit, i.location,
                                method, self.printer if name in ("filament", "layer_height", "bed_fit") else "part", fix)
                     for i in self.issues if i.check == name]
            if broken and name in NEEDS_A_SOUND_MESH:
                found.append(Diagnostic(code, Verdict.UNKNOWN, f"{name}: can't be measured on a broken surface",
                                        method=method, source="part", fix=CHECKS["mesh"][2]))
            runs.append(CheckRun(name, method, tuple(found)))
        return Report(f"{self.printer}, {self.filament}", tuple(runs), self.skipped)

    def to_dict(self) -> dict:
        """The shared report, with the measurements beside it."""
        measured = {k: v for k, v in asdict(self).items() if k not in ("issues", "skipped")}
        return {**measured, **self.to_report().to_dict()}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    def __str__(self) -> str:
        mm = lambda v: "n/a" if v is None else f"{v:.2f} mm"
        lines = [
            f"{'PASS' if self.ok else 'FAIL'}  {self.printer}, {self.filament}, "
            f"{self.nozzle_diameter:g} mm nozzle, {self.layer_height:g} mm layers",
            f"  size      {' x '.join(f'{v:.1f}' for v in self.size)} mm (fits: {'yes' if self.bed_fit else 'no'})",
            f"  overhang  {self.overhang_area:.1f} mm2, plus {self.bridge_area:.1f} mm2 that can bridge",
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
