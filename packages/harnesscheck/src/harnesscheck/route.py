"""Wires that cross joints: long enough in every pose, and not bent too tight."""
from __future__ import annotations

import itertools

import numpy as np
from cadcore.report import Diagnostic, Severity, Verdict

from .model import Harness, Wire

SAMPLES = 19       # angles per joint
MOST_JOINTS = 4    # more would take too many poses
BEND_FACTOR = 10   # times the outer diameter, igus's general rule for cables that move
BEND_SOURCE = "https://www.igus.eu/info/unharnessed-cables-bend-radius"


def _moving(harness: Harness, wire: Wire) -> list:
    """Joints that move some of the path's points relative to others."""
    chains = [[j.name for j in harness.chain(link)] for link, _ in wire.path]
    every = set().union(*map(set, chains)) - set.intersection(*map(set, chains))
    return [j for j in harness.joints if j.name in every]


def _length(harness: Harness, wire: Wire, angles: dict) -> float:
    points = []
    for link, point in wire.path:
        pose = np.eye(4)
        for joint in harness.chain(link):
            pose = pose @ joint.transform(angles.get(joint.name, 0.0))
        points.append((pose @ (*point, 1.0))[:3])
    return float(np.linalg.norm(np.diff(points, axis=0), axis=1).sum())


class Reach:
    name, method = "reach", "sampled"

    def __init__(self, harness: Harness):
        self.harness = harness

    def run(self):
        out = [Diagnostic("W054", Verdict.PASS, f"{w.name} has no path, so its reach and bend weren't checked",
                          severity=Severity.WARNING, source=w.name, fix="give its path, even if it stays on one link")
               for w in self.harness.wires if self.harness.joints and not w.path]
        for wire in (w for w in self.harness.wires if w.path):
            joints = _moving(self.harness, wire)
            if len(joints) > MOST_JOINTS:
                out.append(Diagnostic("W051", Verdict.UNKNOWN, f"{wire.name} crosses {len(joints)} joints; at most "
                                      f"{MOST_JOINTS} are sampled", source=wire.name, fix="split the wire's path"))
                continue
            poses = itertools.product(*(np.linspace(*j.limits, SAMPLES) for j in joints))
            need, angles = max((_length(self.harness, wire, a), tuple(a.items()))
                               for a in ({j.name: float(v) for j, v in zip(joints, pose)} for pose in poses))
            if need > wire.length + 1e-9:
                where = ", ".join(f"{name} {angle:.0f} deg" for name, angle in angles) or "any pose"
                out.append(Diagnostic("W050", Verdict.FAIL, f"{wire.name} is {wire.length:g} mm but needs {need:.1f} mm "
                                      f"at {where}", value=wire.length, limit=need, unit="mm", source=wire.name,
                                      fix="cut it longer or route it nearer the joint axis"))
        return out


class Bends:
    name, method = "bend", "static"

    def __init__(self, harness: Harness):
        self.harness = harness

    def run(self):
        out = []
        for wire in (w for w in self.harness.wires if w.path and _moving(self.harness, w)):
            if wire.od is None or wire.bend_radius is None:
                out.append(Diagnostic("W053", Verdict.UNKNOWN, f"{wire.name} crosses a moving joint with no od or "
                                      "bend_radius", source=wire.name, fix="give both"))
            elif wire.bend_radius < BEND_FACTOR * wire.od:
                out.append(Diagnostic("W052", Verdict.FAIL, f"{wire.name} bends to {wire.bend_radius:g} mm radius at a "
                                      "moving joint", value=wire.bend_radius, limit=BEND_FACTOR * wire.od, unit="mm",
                                      source=BEND_SOURCE, fix="make a wider loop, or use a thinner wire"))
        return out
