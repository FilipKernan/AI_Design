"""Copper wire: size, resistance and how much current it may carry."""
from __future__ import annotations

import math

# Annealed copper at 20 deg C (the International Annealed Copper Standard, NBS Handbook 100).
RESISTIVITY = 1.7241e-8  # ohm m
PER_KELVIN = 0.00393

# ECSS-Q-ST-30-11C Rev.2, Table C-3: one copper wire rated 150 deg C, in vacuum, 70 deg C around it.
RATED_AMPS = {28: 1.9, 26: 2.7, 24: 3.4, 22: 5.6, 20: 7.7, 18: 10.6, 16: 14.0, 14: 18.1, 12: 26.7}
RATED_RISE = 80.0  # K
# Same standard, Table 6-41: fully loaded bundle of this many wires.
BUNDLE = ((1, 1.0), (2, 0.9), (3, 0.81), (4, 0.76), (5, 0.71), (6, 0.66), (7, 0.62), (8, 0.6), (9, 0.59),
          (10, 0.57), (15, 0.49), (25, 0.4), (50, 0.29), (100, 0.21), (200, 0.15), (300, 0.12))
SOURCE = "ECSS-Q-ST-30-11C Rev.2, tables C-3 and 6-41"


def area(awg: int) -> float:
    """Conductor cross-section in mm2, from the AWG definition."""
    return math.pi / 4 * (0.127 * 92 ** ((36 - awg) / 39)) ** 2


def resistance(awg: int, length: float, temperature: float) -> float:
    """Ohms for `length` mm of solid copper at `temperature` deg C."""
    return RESISTIVITY * (1 + PER_KELVIN * (temperature - 20)) * (length / 1000) / (area(awg) * 1e-6)


def ampacity(awg: int, rise: float, wires: int = 1) -> float | None:
    """Most amps for a wire allowed to warm by `rise` K in a bundle of `wires`; None if not tabulated.

    The table is for an 80 K rise. Heating goes with current squared, so a smaller rise scales by its square
    root. A larger one is not credited. Between bundle rows the larger bundle is used.
    """
    factor = next((f for n, f in BUNDLE if wires <= n), None)
    if awg not in RATED_AMPS or factor is None:
        return None
    return RATED_AMPS[awg] * math.sqrt(max(0.0, min(1.0, rise / RATED_RISE))) * factor
