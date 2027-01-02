"""Write a harness as WireViz YAML. WireViz (GPL) draws it and lists the parts; it is never imported."""
from __future__ import annotations

import yaml

from .model import Harness


def to_wireviz(harness: Harness) -> str:
    connectors = {d.name: {"type": type(d).__name__, "pinlabels": list(d.pins)} for d in harness.devices}
    cables, connections = {}, []
    for w in harness.wires:
        cables[w.name] = {"gauge": f"{w.awg} AWG", "length": w.length / 1000, "wirecount": 1,
                          **({"colors": [w.colour]} if w.colour else {})}
        (a, pin_a), (b, pin_b) = w.ends
        connections.append([{a: pin_a}, {w.name: 1}, {b: pin_b}])
    return yaml.safe_dump({"connectors": connectors, "cables": cables, "connections": connections}, sort_keys=False)
