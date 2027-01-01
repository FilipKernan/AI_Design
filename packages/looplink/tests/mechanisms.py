"""Flat mechanisms in the XZ plane with known motion. Lengths are mm."""
from cadcore.joint import Closure, RotatingJoint

from looplink.mechanism import Linkage

Y = (0, 1, 0)


def hinge(name, parent, child, x, z, limits=(-180, 180)):
    return RotatingJoint(name, parent, child, Y, limits, origin=(x, 0, z))


def parallel_lift():
    """Cranks 40 long, 80 apart, coupler on top: the coupler never tilts."""
    return Linkage("lift", ["ground", "left", "coupler", "right"],
                   [hinge("a", "ground", "left", 0, 0), hinge("b", "left", "coupler", 0, 40),
                    hinge("d", "ground", "right", 80, 0)],
                   [Closure("c", "coupler", "right", (80, 0, 40), Y)], drivers=["a"])


def double_lift():
    """Two loops: a third crank on the same coupler."""
    lift = parallel_lift()
    return Linkage("double", [*lift.links, "third"], [*lift.joints, hinge("e", "ground", "third", 160, 0)],
                   [*lift.closures, Closure("f", "coupler", "third", (160, 0, 40), Y)], drivers=["a"])


def five_bar():
    """Two motors on the ground, two rods meeting above."""
    return Linkage("five", ["ground", "l1", "l2", "r1", "r2"],
                   [hinge("ml", "ground", "l1", 0, 0), hinge("el", "l1", "l2", -30, 40),
                    hinge("mr", "ground", "r1", 60, 0), hinge("er", "r1", "r2", 90, 40)],
                   [Closure("tip", "l2", "r2", (30, 0, 90), Y)], drivers=["ml", "mr"])


def short_rocker():
    """The crank can't go all the way round: ground 100, crank 60, coupler 70, rocker 50."""
    return Linkage("short", ["ground", "crank", "coupler", "rocker"],
                   [hinge("a", "ground", "crank", 0, 0), hinge("b", "crank", "coupler", 0, 60),
                    hinge("d", "ground", "rocker", 100, 0)],
                   [Closure("c", "coupler", "rocker", (68.64, 0, 46.86), Y)], drivers=["a"])
