"""Build fit coupons: rows of holes, pegs and slots whose size steps around a nominal."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import yaml
from cadcore.profiles import load_printer
from build123d import (Align, Box, Compound, Cylinder, FontStyle, Location, Part, Rot, Text,
                       export_step, export_stl, extrude)

KINDS = ("hole", "peg", "slot")
WALL = 4.0         # solid material between neighbouring features
LABEL = 4.0        # text height
LABEL_BAND = 7.0   # strip of plate reserved for text
ENGRAVE = 0.6
ROW_GAP = 5.0
FOOT = (18.0, 2.0)  # width and height of the foot under upright plates
LOW = (Align.MIN, Align.MIN, Align.MIN)
ON_BED = (Align.CENTER, Align.CENTER, Align.MIN)
COLUMNS = ["printer", "filament", "direction", "kind", "nominal", "drawn", "repeat", "measured", "feel"]


@dataclass(frozen=True)
class Feature:
    kind: str
    size: float
    test_with: str = ""


@dataclass(frozen=True)
class CouponConfig:
    offsets: tuple[float, ...]
    thickness: float
    features: tuple[Feature, ...]
    directions: tuple[str, ...] = ("flat", "upright")


def printers() -> dict:
    """The printers coupons can be made for, by short name."""
    out = {}
    for short in ("p1p", "mk3"):
        p = load_printer(short)
        corner = [max((a[i] for a in p.excluded_areas), default=0) for i in (2, 3)]
        out[short] = {"name": p.name, "volume": list(p.build_volume), "nozzle": p.nozzle_diameter, "keep_out": corner}
    return out


def load_config(path: str | Path) -> CouponConfig:
    raw = yaml.safe_load(Path(path).read_text())
    features = tuple(Feature(f["kind"], float(f["size"]), f.get("test_with", "")) for f in raw["features"])
    offsets = tuple(float(o) for o in raw["offsets"])
    if not features or not offsets:
        raise ValueError("the config needs at least one feature and one offset")
    if len(set(offsets)) != len(offsets):
        raise ValueError("offsets must not repeat")
    if len({(f.kind, f.size) for f in features}) != len(features):
        raise ValueError("each kind and size may appear only once")
    for f in features:
        if f.kind not in KINDS:
            raise ValueError(f"unknown kind {f.kind!r}; use one of {', '.join(KINDS)}")
        if f.size + min(offsets) <= 0:
            raise ValueError(f"{f.kind} {f.size} mm is smaller than its offsets")
    thickness = float(raw.get("thickness", 8))
    if thickness < 2:
        raise ValueError("thickness must be at least 2 mm")
    directions = tuple(raw.get("directions", ("flat", "upright")))
    if not directions or set(directions) - {"flat", "upright"}:
        raise ValueError("directions must be flat, upright or both")
    return CouponConfig(offsets, thickness, features, directions)


def _label(text: str, x: float, y: float, top: float) -> Part:
    face = Text(text, font_size=LABEL, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER))
    return extrude(Location((x, y, top - ENGRAVE)) * face, ENGRAVE)


def _row(f: Feature, cfg: CouponConfig) -> Part:
    """One plate lying flat, corner at the origin, features stepping along X."""
    biggest = f.size + max(cfg.offsets)
    pitch = max(biggest + WALL, 13.0)
    head = 11.0  # space for the nominal size
    length = head + pitch * len(cfg.offsets) + WALL / 2
    band = LABEL_BAND + biggest + 2 * WALL
    t = 3.0 if f.kind == "peg" else cfg.thickness
    if f.kind == "slot":
        band = LABEL_BAND + 12.0
    plate = Box(length, band, t, align=LOW)
    cuts = [_label(f"{f.size:g}", head / 2, LABEL_BAND / 2 + 0.5, t)]
    y = LABEL_BAND + WALL + biggest / 2
    for i, off in enumerate(cfg.offsets):
        x, d = head + pitch * (i + 0.5), f.size + off
        cuts.append(_label(f"{off:+.1f}" if off else "0", x, LABEL_BAND / 2 + 0.5, t))
        if f.kind == "hole":
            cuts.append(Location((x, y, 0)) * Cylinder(d / 2, t, align=ON_BED))
        elif f.kind == "slot":
            cuts.append(Location((x, LABEL_BAND + 1, 0)) * Box(d, 12.0, t, align=(Align.CENTER, Align.MIN, Align.MIN)))
        else:
            plate += Location((x, y, t)) * Cylinder(d / 2, cfg.thickness, align=ON_BED)
    for c in cuts:
        plate -= c
    return plate


def _stand(row: Part) -> Part:
    """Stand a flat plate on its long edge with a foot, so holes print sideways and slots open upward."""
    up = Rot(90, 0, 0) * row
    b = up.bounding_box()
    up = Location((-b.min.X, -b.min.Y + (FOOT[0] - b.size.Y) / 2, -b.min.Z)) * up
    return up + Box(b.size.X, FOOT[0], FOOT[1], align=LOW)


def build_coupons(cfg: CouponConfig, printer: str) -> dict[str, Compound]:
    """Return one printable layout per file name, already the right way up."""
    if printer not in printers():
        raise ValueError(f"unknown printer {printer!r}; known: {', '.join(printers())}")
    volume = printers()[printer]["volume"]
    keep_out = printers()[printer].get("keep_out", [0, 0])
    out = {}
    for kind in KINDS:
        rows = [_row(f, cfg) for f in cfg.features if f.kind == kind]
        if not rows:
            continue
        layouts = {"flat": rows} if "flat" in cfg.directions else {}
        if "upright" in cfg.directions and kind != "peg":  # sideways pegs would need support, which spoils the size being measured
            layouts["upright"] = [_stand(r) for r in rows]
        for direction, parts in layouts.items():
            placed, y = [], 0.0
            for i, p in enumerate(parts):
                part = Location((0, y, 0)) * p
                part.label = f"{kind}_{direction}_{i}"
                placed.append(part)
                y += p.bounding_box().size.Y + ROW_GAP
            layout = Compound(label=f"{kind}s_{direction}", children=placed)
            s = layout.bounding_box().size
            # Leave the printer's unusable front corner clear on both sides, since slicers centre the part.
            usable = (volume[0] - 2 * keep_out[0], volume[1], volume[2])
            for axis, have, limit in zip("XYZ", (s.X, s.Y, s.Z), usable):
                if have > limit:
                    raise ValueError(f"{kind}s {direction}: {have:.1f} mm on {axis} is over the "
                                     f"{limit:g} mm limit by {have - limit:.1f} mm; use fewer sizes or offsets")
            out[f"{kind}s_{direction}"] = layout
    return out


def write_coupons(cfg: CouponConfig, printer: str, filament: str, out: str | Path, repeats: int = 3) -> list[Path]:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    sheet = out / f"{printer}_{filament}_measurements.csv"
    if sheet.exists():
        raise FileExistsError(f"{sheet} already exists and may hold your measurements; move it first")
    layouts, written = build_coupons(cfg, printer), []
    for name, layout in layouts.items():
        for ext, export in (("stl", export_stl), ("step", export_step)):
            path = out / f"{printer}_{filament}_{name}.{ext}"
            kwargs = {"angular_tolerance": 0.05} if ext == "stl" else {}  # keeps holes round to about 0.003 mm
            if not export(layout, str(path), **kwargs):
                raise OSError(f"could not write {path}")
            written.append(path)
    with sheet.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(COLUMNS)
        for name in layouts:
            kind, direction = name.split("s_")
            for f in cfg.features:
                if f.kind != kind:
                    continue
                for rep in range(1, repeats + 1):
                    for off in cfg.offsets:
                        w.writerow([printer, filament, direction, kind, f"{f.size:g}", f"{f.size + off:.2f}", rep, "", ""])
    return [*written, sheet]
