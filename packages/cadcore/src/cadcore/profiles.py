"""Printer and filament inputs: built-in names, YAML files, dicts or objects."""
from __future__ import annotations

import math
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

import yaml

_HERE = Path(__file__).parent
ALIASES = {"p1p": "bambu_p1p", "mk3": "prusa_mk3"}  # short names used on coupons


def _positive(owner: str, **values: float) -> None:
    for key, value in values.items():
        if not (value > 0 and math.isfinite(value)):
            raise ValueError(f"{owner}: {key} must be greater than 0, got {value}")


@dataclass(frozen=True)
class Printer:
    name: str
    build_volume: tuple[float, float, float]  # mm
    nozzle_diameter: float = 0.4  # mm
    max_nozzle_temp: float = 300  # deg C
    max_bed_temp: float = 100  # deg C
    enclosed: bool = False
    excluded_areas: tuple[tuple[float, float, float, float], ...] = ()  # mm x0,y0,x1,y1

    def __post_init__(self):
        volume = tuple(float(v) for v in self.build_volume)
        if len(volume) != 3:
            raise ValueError(f"{self.name}: build_volume needs 3 values (X, Y, Z)")
        areas = tuple(tuple(float(v) for v in a) for a in self.excluded_areas)
        if any(len(a) != 4 or a[0] >= a[2] or a[1] >= a[3] for a in areas):
            raise ValueError(f"{self.name}: each excluded area must be x0, y0, x1, y1")
        object.__setattr__(self, "build_volume", volume)
        object.__setattr__(self, "excluded_areas", areas)
        _positive(self.name, x=volume[0], y=volume[1], z=volume[2], nozzle_diameter=self.nozzle_diameter)


@dataclass(frozen=True)
class Filament:
    name: str
    density: float  # g/cm3
    nozzle_temp: float  # deg C
    bed_temp: float  # deg C
    max_overhang_angle: float = 45  # deg from vertical
    needs_enclosure: bool = False
    max_bridge: float = 10  # mm, longest gap it crosses without support

    def __post_init__(self):
        _positive(self.name, density=self.density, max_bridge=self.max_bridge)
        if not 0 < self.max_overhang_angle < 90:
            raise ValueError(f"{self.name}: max_overhang_angle must be between 0 and 90")


def available(kind: str) -> list[str]:
    """Built-in profile names. kind is 'printers' or 'filaments'."""
    return sorted(p.stem for p in (_HERE / kind).glob("*.yaml"))


def _load(cls, kind: str, source: Any, overrides: dict):
    if isinstance(source, cls):
        return replace(source, **overrides)
    if isinstance(source, dict):
        data = dict(source)
    else:
        path = Path(source)
        if path.suffix.lower() not in (".yaml", ".yml"):
            name = ALIASES.get(str(source).lower(), str(source).lower())
            path = _HERE / kind / f"{name}.yaml"
            if name not in available(kind):
                raise ValueError(
                    f"Unknown {kind[:-1]} '{source}'. Built in: {', '.join(available(kind))}. "
                    "Or give a path to a .yaml profile."
                )
        data = yaml.safe_load(path.read_text())
    data.update(overrides)
    unknown = set(data) - {f.name for f in fields(cls)}
    if unknown:
        raise ValueError(f"Unknown {kind[:-1]} setting: {', '.join(sorted(unknown))}")
    return cls(**data)


def load_printer(source: str | Path | dict | Printer, **overrides) -> Printer:
    """load_printer('bambu_p1p', nozzle_diameter=0.6)"""
    return _load(Printer, "printers", source, overrides)


def load_filament(source: str | Path | dict | Filament, **overrides) -> Filament:
    """load_filament('petg', max_overhang_angle=50)"""
    return _load(Filament, "filaments", source, overrides)
