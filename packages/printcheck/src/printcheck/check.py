from __future__ import annotations

from .geometry import bed_placement, is_bridge, orientations, overhangs, thickness, to_mesh
from .profiles import load_filament, load_printer
from .report import Issue, PrintReport

MIN_WALL_LINES = 2  # a wall should be at least this many nozzle widths
MIN_FLOOR_LAYERS = 3  # a floor should be at least this many layers
MIN_OVERHANG_AREA = 1.0  # mm2, smaller patches are counted but not listed
MAX_LISTED = 10  # issues listed per check


def _inside_out_bodies(mesh) -> int:
    """Bodies wound inwards that aren't cavities, which are wound inwards on purpose."""
    bodies = mesh.split(only_watertight=False)
    solid = [b for b in bodies if b.volume > 0]
    return sum(1 for b in bodies if b.volume < 0 and not any(s.contains(b.vertices[:1])[0] for s in solid))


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
    printer = load_printer(printer, **({"nozzle_diameter": nozzle_diameter} if nozzle_diameter else {}))
    filament = load_filament(filament)
    if not layer_height > 0:
        raise ValueError("layer_height must be greater than 0")
    mesh = to_mesh(part)
    if mesh.is_empty or not len(mesh.faces):
        raise ValueError("The part has no geometry")
    issues: list[Issue] = []
    add = lambda *a, **k: issues.append(Issue(*a, **k))
    nozzle = printer.nozzle_diameter

    # Printer and filament
    if filament.nozzle_temp > printer.max_nozzle_temp:
        add("error", "filament", f"{filament.name} prints at {filament.nozzle_temp:g} C, above this printer's nozzle limit",
            filament.nozzle_temp, printer.max_nozzle_temp, "C")
    if filament.bed_temp > printer.max_bed_temp:
        add("error", "filament", f"{filament.name} needs a {filament.bed_temp:g} C bed, above this printer's limit",
            filament.bed_temp, printer.max_bed_temp, "C")
    if filament.needs_enclosure and not printer.enclosed:
        add("warning", "filament", f"{filament.name} tends to warp and crack on an open printer; use an enclosure")
    if layer_height > 0.8 * nozzle + 1e-9:
        add("error", "layer_height", f"{layer_height:g} mm layers are too tall for a {nozzle:g} mm nozzle",
            layer_height, round(0.8 * nozzle, 3), "mm")

    # Mesh health
    if not mesh.is_watertight:
        add("error", "mesh", "The surface has holes, so the volume and thickness can't be trusted")
    elif mesh.volume < 0 or _inside_out_bodies(mesh):
        add("error", "mesh", "The surface is inside out (its normals point inwards), so thickness can't be measured")

    # Bed fit
    fits, angle, excess = bed_placement(mesh, printer.build_volume, printer.excluded_areas)
    limits = dict(zip("XYZ", printer.build_volume))
    for axis, over in excess:
        add("error", "bed_fit", f"{over:.1f} mm too long in {axis}", round(over + limits[axis], 2), limits[axis], "mm")
    if not fits and not excess:
        add("error", "bed_fit", "No room once the printer's excluded areas are avoided")
    if fits and angle:
        add("warning", "bed_fit", f"Fits only when turned {angle:g} degrees on the bed", angle, unit="deg")

    # Overhangs
    everything = overhangs(mesh, filament.max_overhang_angle, layer_height)
    regions = [r for r in everything if not is_bridge(mesh, r.faces, filament.max_bridge)]
    listed = [r for r in regions if r.value >= MIN_OVERHANG_AREA]
    for r in listed[:MAX_LISTED]:
        add("warning", "overhang", f"{r.value:.1f} mm2 may need support (over {filament.max_overhang_angle:g} degrees)",
            round(r.value, 2), MIN_OVERHANG_AREA, "mm2", r.location)

    # Orientation
    better = None
    if orient and listed and mesh.is_watertight:
        now, *others = orientations(mesh, printer.build_volume, printer.excluded_areas,
                                    filament.max_overhang_angle, layer_height, filament.max_bridge)
        if others and others[0].support_volume < 0.7 * now.support_volume:
            better = others[0].rotation
            saved = 100 * (1 - others[0].support_volume / now.support_volume)
            add("warning", "orientation", "Turning it by ({:g}, {:g}, {:g}) degrees about X, Y, Z would cut support "
                "by about {:.0f}%. Check layer direction against the load first".format(*better, saved),
                round(saved, 1), unit="%")

    # Walls and floors
    t = thickness(mesh)
    for upright, name, limit, why in (
        (True, "min_wall", MIN_WALL_LINES * nozzle, f"{MIN_WALL_LINES} nozzle widths"),
        (False, "min_floor", MIN_FLOOR_LAYERS * layer_height, f"{MIN_FLOOR_LAYERS} layers"),
    ):
        for r in t.thin_regions(upright, limit)[:MAX_LISTED]:
            # Thinner than one line or layer can't be printed at all.
            severity = "error" if r.value < (nozzle if upright else layer_height) - 0.02 else "warning"
            add(severity, name, f"{r.value:.2f} mm, under the {limit:.2f} mm minimum ({why})",
                round(r.value, 3), round(limit, 3), "mm", r.location)

    sliced = None
    if slice:
        from .slicer import slice_part

        sliced = slice_part(mesh, printer, filament, layer_height, infill, slicer_config)

    issues.sort(key=lambda i: i.severity != "error")
    rounded = lambda v: None if v is None else round(v, 3)
    return PrintReport(
        printer=printer.name, filament=filament.name, nozzle_diameter=nozzle, layer_height=layer_height,
        size=tuple(round(float(v), 2) for v in mesh.extents),
        solid_mass_g=round(abs(float(mesh.volume)) * filament.density / 1000, 2),
        bed_fit=fits, overhang_area=round(sum(r.value for r in regions), 2),
        min_wall=rounded(t.minimum(True)), min_floor=rounded(t.minimum(False)), issues=issues,
        bridge_area=round(sum(r.value for r in everything) - sum(r.value for r in regions), 2),
        better_rotation=better, slice=sliced, skipped=() if orient else ("orientation",),
    )
