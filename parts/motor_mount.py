"""Parametric L-shaped motor mount.

Prints with the motor plate flat on the bed, without support. The motor bolts to that flat outer
face, so the base screws stay reachable from above.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, fields
from pathlib import Path

import yaml
from build123d import Align, Box, Cylinder, Location, Part, Plane, Polyline, Rot, export_step, export_stl, extrude, make_face

from fits import drawn_size, load_calibration

EDGE = 3.0  # least plastic between a screw hole and an edge
CORNER = (Align.CENTER, Align.MIN, Align.MIN)


@dataclass(frozen=True)
class MountParams:
    printer: str
    filament: str
    motor_face: float
    motor_bolts: float
    motor_pilot: float
    motor_screw: float
    plate: float
    base_depth: float
    base_screw: float
    base_bolts: float
    rib: float

    @classmethod
    def load(cls, path: str | Path) -> "MountParams":
        raw = yaml.safe_load(Path(path).read_text())
        unknown = set(raw) - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"unknown parameter: {', '.join(sorted(unknown))}")
        return cls(**raw)


def build(p: MountParams, calibration: dict | None = None) -> tuple[Part, dict]:
    """Return the part, as printed, and every hole size with its source."""
    holes = {
        "motor_pilot": drawn_size(p.motor_pilot, "loose", calibration=calibration),
        "motor_screw": drawn_size(p.motor_screw, "loose", calibration=calibration),
        "base_screw": drawn_size(p.base_screw, "loose", direction="upright", calibration=calibration),
    }
    pilot, screw, base = (holes[k].drawn for k in ("motor_pilot", "motor_screw", "base_screw"))
    width = p.motor_face + 2 * p.rib + 1.0           # leaves room for the motor screw heads
    cy = p.plate + 0.5 + p.motor_face / 2            # motor centre above the base
    height = cy + max(p.motor_face / 2, p.motor_bolts / 2 + screw / 2 + EDGE)
    head = 0.95 * p.motor_screw                      # screw head radius, slightly generous
    if (p.motor_bolts * 2**0.5 - pilot - screw) / 2 < EDGE:
        raise ValueError("motor screws are too close to the centre hole")
    if p.motor_bolts / 2 + head > width / 2 - p.rib or cy - p.motor_bolts / 2 - head < p.plate:
        raise ValueError("motor screw heads would hit the ribs or the base")
    if p.base_bolts + base + 2 * EDGE > width - 2 * p.rib:
        raise ValueError("base screws run into the ribs; reduce base_bolts")
    if p.base_depth < base + 2 * EDGE:
        raise ValueError("base_depth is too short for its screws")
    # X across, Y up the motor plate from the base, Z away from the bed.
    part = Box(width, height, p.plate, align=CORNER)
    part += Box(width, p.plate, p.plate + p.base_depth, align=CORNER)
    tri = make_face(Plane.YZ * Polyline((p.plate, p.plate), (height, p.plate), (p.plate, p.plate + p.base_depth), close=True))
    for x in (-width / 2, width / 2 - p.rib):
        part += Location((x, 0, 0)) * extrude(tri, p.rib, dir=(1, 0, 0))
    part -= Location((0, cy, p.plate / 2)) * Cylinder(pilot / 2, 2 * p.plate)
    h = p.motor_bolts / 2
    for x in (-h, h):
        for y in (-h, h):
            part -= Location((x, cy + y, p.plate / 2)) * Cylinder(screw / 2, 2 * p.plate)
        part -= Location((x * p.base_bolts / p.motor_bolts, p.plate / 2, p.plate + p.base_depth / 2)) * Rot(90, 0, 0) * Cylinder(base / 2, 2 * p.plate)
    return part, holes


def main() -> None:
    p = MountParams.load(sys.argv[1] if len(sys.argv) > 1 else "config/motor_mount.yaml")
    part, holes = build(p, load_calibration(p.printer, p.filament))
    Path("out").mkdir(exist_ok=True)
    export_stl(part, "out/motor_mount.stl")
    export_step(part, "out/motor_mount.step")
    for name, s in holes.items():
        print(f"{name}: draw {s.drawn} mm for a {s.part} mm part ({s.source})")


if __name__ == "__main__":
    main()
