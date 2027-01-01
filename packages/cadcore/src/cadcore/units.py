"""Units. The base units are mm, g and s; dimensions are powers of (length, mass, time)."""
from fractions import Fraction

# name: (size in base units, dimensions)
UNITS = {
    "mm": (1, (1, 0, 0)), "cm": (10, (1, 0, 0)), "m": (1000, (1, 0, 0)),
    "g": (1, (0, 1, 0)), "kg": (1000, (0, 1, 0)), "s": (1, (0, 0, 1)),
    "N": (10**6, (1, 1, -2)), "Nm": (10**9, (2, 1, -2)),
}

NAMES = {(1, 0, 0): "length", (0, 1, 0): "mass", (0, 0, 1): "time", (0, 0, 0): "plain number", (2, 0, 0): "area",
         (3, 0, 0): "volume", (1, 1, -2): "force", (2, 1, -2): "torque", (1, 0, -1): "speed", (1, 0, -2): "acceleration",
         (-3, 1, 0): "density", (0, 0, -1): "rate"}
# Units used to show values: name and size in the base units mm, g, s.
SHOWN = {(1, 0, 0): ("mm", 1), (0, 1, 0): ("g", 1), (0, 0, 1): ("s", 1), (2, 0, 0): ("mm²", 1), (3, 0, 0): ("mm³", 1),
         (1, 1, -2): ("N", 10**6), (2, 1, -2): ("N·mm", 10**6), (1, 0, -1): ("mm/s", 1), (1, 0, -2): ("mm/s²", 1),
         (-3, 1, 0): ("g/cm³", Fraction(1, 1000)), (0, 0, -1): ("/s", 1), (0, 0, 0): ("", 1)}
