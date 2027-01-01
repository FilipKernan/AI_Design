from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field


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

    @property
    def ok(self) -> bool:
        """True when there are no errors. Warnings may remain."""
        return not any(i.severity == "error" for i in self.issues)

    def to_dict(self) -> dict:
        return {"ok": self.ok, **asdict(self)}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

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
