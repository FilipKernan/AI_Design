"""Check a robot's wiring. Lengths are mm, currents A, voltages V, temperatures deg C."""
from .copper import ampacity, resistance
from .model import Connector, Fuse, Harness, Load, Supply, Wire
from .run import check
from .wireviz import to_wireviz

__all__ = ["Connector", "Fuse", "Harness", "Load", "Supply", "Wire", "ampacity", "check", "resistance", "to_wireviz"]
