from __future__ import annotations

import math
from functools import cached_property

from cadcore.report import Diagnostic, Severity, Verdict, run_checks

from .geometry import bed_placement, is_bridge, orientations, overhangs, thickness, to_mesh
from .profiles import load_filament, load_printer
from .report import PrintReport

MIN_WALL_LINES = 2  # a wall should be at least this many nozzle widths
MIN_FLOOR_LAYERS = 3  # a floor should be at least this many layers
MIN_OVERHANG_AREA = 1.0  # mm2, smaller patches are counted but not listed
MAX_LISTED = 10  # issues listed per check


def _inside_out_bodies(mesh) -> int:
    """Bodies wound inwards that aren't cavities, which are wound inwards on purpose."""
    bodies = mesh.split(only_watertight=False)
    solid = [b for b in bodies if b.volume > 0]
    return sum(1 for b in bodies if b.volume < 0 and not any(s.contains(b.vertices[:1])[0] for s in solid))


class Part:
    """The part and how it is to be printed, which every check reads."""

    def __init__(self, mesh, printer, filament, layer_height, orient):
        self.mesh, self.printer, self.filament = mesh, printer, filament
        self.layer_height, self.orient = layer_height, orient

    @cached_property
    def sound(self) -> bool:
        """A closed surface facing outwards. Without it nothing inside the part can be measured."""
        return bool(self.mesh.is_watertight and self.mesh.volume > 0 and not _inside_out_bodies(self.mesh))

    @cached_property
    def bed(self):
        return bed_placement(self.mesh, self.printer.build_volume, self.printer.excluded_areas)

    @cached_property
    def overhangs(self):
        """(every patch, the ones too long to bridge)."""
        every = overhangs(self.mesh, self.filament.max_overhang_angle, self.layer_height)
        return every, [r for r in every if not is_bridge(self.mesh, r.faces, self.filament.max_bridge)]

    @property
    def listed_overhangs(self):
        return [r for r in self.overhangs[1] if r.value >= MIN_OVERHANG_AREA]

    @cached_property
    def thickness(self):
        return thickness(self.mesh)


class PrintCheck:
    """One printing check, with the shared `Check` interface. Adding a check adds a subclass."""
    name = code = fix = ""
    method = "measured"

    def __init__(self, part: Part):
        self.part = part

    @property
    def source(self) -> str:
        return "part"

    def run(self) -> list[Diagnostic]:
        raise NotImplementedError

    def found(self, severity, message, value=None, limit=None, unit="", location=None) -> Diagnostic:
        verdict = Verdict.FAIL if severity == "error" else Verdict.PASS
        return Diagnostic(self.code, verdict, f"{self.name}: {message}", Severity(severity), value, limit, unit,
                          location, self.method, self.source, self.fix)

    def undecided(self, message) -> Diagnostic:
        return Diagnostic(self.code, Verdict.UNKNOWN, f"{self.name}: {message}", method=self.method,
                          source=self.source, fix=MeshCheck.fix)


class MachineCheck(PrintCheck):
    """A check of the settings against the printer."""
    method = "static"

    @property
    def source(self):
        return self.part.printer.name


class FilamentCheck(MachineCheck):
    name, code = "filament", "P001"
    fix = "choose a filament this printer can heat, or another printer"

    def run(self):
        f, printer, out = self.part.filament, self.part.printer, []
        if f.nozzle_temp > printer.max_nozzle_temp:
            out.append(self.found("error", f"{f.name} prints at {f.nozzle_temp:g} C, above this printer's nozzle limit",
                                  f.nozzle_temp, printer.max_nozzle_temp, "C"))
        if f.bed_temp > printer.max_bed_temp:
            out.append(self.found("error", f"{f.name} needs a {f.bed_temp:g} C bed, above this printer's limit",
                                  f.bed_temp, printer.max_bed_temp, "C"))
        if f.needs_enclosure and not printer.enclosed:
            out.append(self.found("warning", f"{f.name} tends to warp and crack on an open printer; use an enclosure"))
        return out


class LayerHeightCheck(MachineCheck):
    name, code = "layer_height", "P002"
    fix = "use a layer height of 80% of the nozzle width or less"

    def run(self):
        layer, nozzle = self.part.layer_height, self.part.printer.nozzle_diameter
        if layer <= 0.8 * nozzle + 1e-9:
            return []
        return [self.found("error", f"{layer:g} mm layers are too tall for a {nozzle:g} mm nozzle",
                           layer, round(0.8 * nozzle, 3), "mm")]


class MeshCheck(PrintCheck):
    name, code = "mesh", "P003"
    fix = "close the holes and point every face outwards, then export again"

    def run(self):
        if not self.part.mesh.is_watertight:
            return [self.found("error", "The surface has holes, so the volume and thickness can't be trusted")]
        if not self.part.sound:
            return [self.found("error", "The surface is inside out (its normals point inwards), "
                               "so thickness can't be measured")]
        return []


class BedFitCheck(MachineCheck):
    name, code, method = "bed_fit", "P004", "measured"
    fix = "make the part smaller, split it, or use a bigger printer"

    def run(self):
        fits, angle, excess = self.part.bed
        limits = dict(zip("XYZ", self.part.printer.build_volume))
        out = [self.found("error", f"{over:.1f} mm too long in {axis}", round(over + limits[axis], 2), limits[axis], "mm")
               for axis, over in excess]
        if not fits and not excess:
            out.append(self.found("error", "No room once the printer's excluded areas are avoided"))
        if fits and angle:
            out.append(self.found("warning", f"Fits only when turned {angle:g} degrees on the bed", angle, unit="deg"))
        return out


class OverhangCheck(PrintCheck):
    name, code = "overhang", "P005"
    fix = "turn the part, chamfer the underside, or print with support"

    def run(self):
        angle = self.part.filament.max_overhang_angle
        return [self.found("warning", f"{r.value:.1f} mm2 may need support (over {angle:g} degrees)",
                           round(r.value, 2), MIN_OVERHANG_AREA, "mm2", r.location)
                for r in self.part.listed_overhangs[:MAX_LISTED]]


class OrientationCheck(PrintCheck):
    name, code = "orientation", "P006"
    fix = "turn the part as suggested, after checking layer direction against the load"
    better: tuple | None = None  # set by run when there is a clearly better way up

    def run(self):
        part = self.part
        if not part.sound:
            return [self.undecided("can't compare ways up on a broken surface")]
        if not part.listed_overhangs:
            return []
        f = part.filament
        now, *others = orientations(part.mesh, part.printer.build_volume, part.printer.excluded_areas,
                                    f.max_overhang_angle, part.layer_height, f.max_bridge)
        if not (others and others[0].support_volume < 0.7 * now.support_volume):
            return []
        self.better = others[0].rotation
        saved = 100 * (1 - others[0].support_volume / now.support_volume)
        return [self.found("warning", "Turning it by ({:g}, {:g}, {:g}) degrees about X, Y, Z would cut support "
                           "by about {:.0f}%. Check layer direction against the load first".format(*self.better, saved),
                           round(saved, 1), unit="%")]


class ThicknessCheck(PrintCheck):
    upright = True

    def limits(self) -> tuple[float, str, float]:
        """(minimum, why, thinnest that prints at all)."""
        raise NotImplementedError

    def run(self):
        limit, why, printable = self.limits()
        out = []
        for r in self.part.thickness.thin_regions(self.upright, limit)[:MAX_LISTED]:
            # Thinner than one line or layer can't be printed at all.
            severity = "error" if r.value < printable - 0.02 else "warning"
            out.append(self.found(severity, f"{r.value:.2f} mm, under the {limit:.2f} mm minimum ({why})",
                                  round(r.value, 3), round(limit, 3), "mm", r.location))
        if not self.part.sound:
            out.append(self.undecided("can't be measured on a broken surface"))
        return out


class WallCheck(ThicknessCheck):
    name, code = "min_wall", "P007"
    fix = "thicken the wall, or use a narrower nozzle"

    def limits(self):
        nozzle = self.part.printer.nozzle_diameter
        return MIN_WALL_LINES * nozzle, f"{MIN_WALL_LINES} nozzle widths", nozzle


class FloorCheck(ThicknessCheck):
    name, code, upright = "min_floor", "P008", False
    fix = "thicken the floor, or use thinner layers"

    def limits(self):
        layer = self.part.layer_height
        return MIN_FLOOR_LAYERS * layer, f"{MIN_FLOOR_LAYERS} layers", layer


CHECKS_RUN = (FilamentCheck, LayerHeightCheck, MeshCheck, BedFitCheck, OverhangCheck, OrientationCheck,
              WallCheck, FloorCheck)


def _measured(measure):
    try:
        return measure()
    except Exception:
        return None


def check(part, printer, filament, *, nozzle_diameter=None, layer_height=0.2, orient=True, slice=False,
          infill=15, slicer_config=None) -> PrintReport:
    """Check a part in its current orientation (+Z up).

    part: build123d shape, trimesh mesh, or path to an STL, 3MF, OBJ, PLY or STEP file
    printer, filament: built-in name, path to a .yaml profile, dict, or profile object
    nozzle_diameter: mm, replaces the printer profile's nozzle
    layer_height: mm
    orient: look for a way up that needs much less support
    slice: also run PrusaSlicer for filament and support weight (it must be installed)
    infill: percent, used when slicing
    slicer_config: PrusaSlicer .ini exported from your own profile; needed for print time
    """
    for name, value in (("layer_height", layer_height), ("nozzle_diameter", nozzle_diameter), ("infill", infill)):
        if value is not None and not math.isfinite(value):
            raise ValueError(f"{name} is {value}; give a number")
    printer = load_printer(printer, **({"nozzle_diameter": nozzle_diameter} if nozzle_diameter else {}))
    filament = load_filament(filament)
    if not layer_height > 0:
        raise ValueError("layer_height must be greater than 0")
    mesh = to_mesh(part)
    if mesh.is_empty or not len(mesh.faces):
        raise ValueError("The part has no geometry")

    subject = Part(mesh, printer, filament, layer_height, orient)
    checks = [cls(subject) for cls in CHECKS_RUN if orient or cls is not OrientationCheck]
    skipped = tuple(name for name, left_out in (("orientation", not orient), ("slice", not slice)) if left_out)
    report = run_checks(f"{printer.name}, {filament.name}", checks, skipped)

    sliced = None
    if slice:
        from .slicer import slice_part

        sliced = slice_part(mesh, printer, filament, layer_height, infill, slicer_config)

    # A measurement that raised has already made its checks unknown, so here it is just missing.
    fits = _measured(lambda: subject.bed[0])
    patches = _measured(lambda: subject.overhangs)
    everything, regions = patches or (None, None)
    t = _measured(lambda: subject.thickness)
    area = lambda found: round(sum(r.value for r in found), 2)
    rounded = lambda v: None if v is None else round(v, 3)
    return PrintReport(
        printer=printer.name, filament=filament.name, nozzle_diameter=printer.nozzle_diameter,
        layer_height=layer_height,
        size=tuple(round(float(v), 2) for v in mesh.extents),
        solid_mass_g=round(abs(float(mesh.volume)) * filament.density / 1000, 2),
        bed_fit=fits, overhang_area=None if patches is None else area(regions),
        min_wall=None if t is None else rounded(t.minimum(True)),
        min_floor=None if t is None else rounded(t.minimum(False)),
        bridge_area=None if patches is None else round(area(everything) - area(regions), 2),
        better_rotation=next((c.better for c in checks if isinstance(c, OrientationCheck)), None),
        slice=sliced, checks=report.checks, skipped=skipped,
    )
