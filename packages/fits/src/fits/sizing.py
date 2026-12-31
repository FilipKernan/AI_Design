"""Work out the size to draw so that a printed feature fits a real part.

hole or slot:  drawn = measured part + clearance + error
peg:           drawn = measured part - clearance - error
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from importlib.resources import files
from pathlib import Path

import yaml

MIN_REPEATS = 3
MARGIN = 0.5  # mm a part may fall outside the tested sizes, since real parts are never exactly nominal


class FitError(ValueError):
    """The requested fit can't be trusted from this printer."""


@dataclass(frozen=True)
class Size:
    drawn: float
    part: float
    clearance: float
    error: float
    fit: str
    source: str       # where the numbers came from
    calibrated: bool  # False means starting guesses: print a coupon before relying on it

    def as_dict(self) -> dict:
        return asdict(self)


def fit_table() -> dict:
    return yaml.safe_load(files("fits").joinpath("data/fits.yaml").read_text())


def load_calibration(printer: str, filament: str, folder: str | Path = "calibration") -> dict | None:
    path = Path(folder) / f"{printer}_{filament}.yaml"
    return yaml.safe_load(path.read_text()) if path.exists() else None


def _interpolate(rows: list[dict], size: float) -> tuple[float, float]:
    """Error and spread at a size. Refuses to guess outside the tested range."""
    rows = sorted(rows, key=lambda r: r["size"])
    if not rows[0]["size"] - MARGIN <= size <= rows[-1]["size"] + MARGIN:
        raise FitError(f"{size:g} mm is outside the tested range of {rows[0]['size']:g} to "
                       f"{rows[-1]['size']:g} mm; add this size to config/coupon.yaml")
    size = min(max(size, rows[0]["size"]), rows[-1]["size"])
    for a, b in zip(rows, rows[1:] or rows):
        if a["size"] <= size <= b["size"]:
            k = 0.0 if a["size"] == b["size"] else (size - a["size"]) / (b["size"] - a["size"])
            return a["error"] + k * (b["error"] - a["error"]), max(a["spread"], b["spread"])
    raise AssertionError("unreachable")


def drawn_size(part: float, fit: str, kind: str = "hole", direction: str = "flat",
               calibration: dict | None = None) -> Size:
    """part is the measured size of the real shaft, bearing, screw or bore, in mm."""
    table = fit_table()
    if fit not in table:
        raise ValueError(f"unknown fit {fit!r}; use one of {', '.join(table)}")
    if kind not in ("hole", "peg", "slot") or direction not in ("flat", "upright"):
        raise ValueError(f"unknown kind {kind!r} or direction {direction!r}")
    if part <= 0:
        raise ValueError("part size must be positive")
    clearance, (low, high) = table[fit]["clearance"], table[fit]["allowed"]
    error, source, ok = 0.0, "starting guess, no coupon measured", False
    if calibration:
        rows = [r for r in calibration["features"] if r["kind"] == kind and r["direction"] == direction]
        name = f"{calibration['printer']} {calibration['filament']}"
        if not rows and fit == "loose":  # clearance holes can live with a guess, as long as it is labelled
            return drawn_size(part, fit, kind, direction)
        if not rows:
            raise FitError(f"no {direction} {kind} has been measured for {name}")
        few = [r for r in rows if r["repeats"] < MIN_REPEATS]
        if few:
            raise FitError(f"{name}: {few[0]['size']:g} mm {kind} has {few[0]['repeats']} repeat prints; "
                           f"{MIN_REPEATS} are needed to know the spread")
        error, spread = _interpolate(rows, part)
        # Repeat prints can land up to one full spread either side of the aim.
        if clearance - spread < low - 1e-9 or clearance + spread > high + 1e-9:
            raise FitError(f"{fit} fit refused: {name} varies by {spread:.2f} mm between prints, but the fit "
                           f"only allows gaps from {low:+.2f} to {high:+.2f} mm")
        source, ok = f"coupon: {name}, {direction} {kind}", True
    sign = -1 if kind == "peg" else 1
    return Size(round(part + sign * (clearance + error), 3), part, clearance, round(error, 3), fit, source, ok)
