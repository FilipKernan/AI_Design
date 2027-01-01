"""Small robots with known answers. Lengths are mm, as everywhere."""
import trimesh
from cadcore.joint import RotatingJoint

from robotexport.model import Closure, Link, Robot

ALUMINIUM = 2.7  # g/cm3


def box(size, centre):
    return trimesh.creation.box(size, trimesh.transformations.translation_matrix(centre))


def link(name, size, centre, **extra):
    return Link(name, [box(size, centre)], ALUMINIUM, **extra)


def pendulum():
    """A bar hanging below a hinge that turns about Y."""
    return Robot("pendulum",
                 [link("base", (20, 10, 10), (0, 20, 0)), link("bar", (10, 6, 120), (0, 0, -60))],
                 [RotatingJoint("hinge", "base", "bar", (0, 1, 0), (-90, 90))])


def arm():
    return Robot("arm",
                 [link("base", (20, 20, 10), (0, 0, -15)), link("upper", (60, 8, 8), (30, 0, 0)),
                  link("fore", (40, 8, 8), (80, 0, 8))],
                 [RotatingJoint("shoulder", "base", "upper", (0, 0, 1), (-90, 90)),
                  RotatingJoint("elbow", "upper", "fore", (0, 1, 0), (-90, 90), origin=(60, 0, 4))])


def four_bar():
    """A parallelogram in the XZ plane: pivots at x=0 and x=80, cranks 40 long, coupler on top."""
    y = (0, 1, 0)
    return Robot("fourbar",
                 [link("ground", (100, 5, 8), (40, 10, -8)), link("left", (6, 5, 40), (0, 0, 20)),
                  link("coupler", (80, 5, 6), (40, -6, 40)), link("right", (6, 5, 40), (80, 0, 20))],
                 [RotatingJoint("a", "ground", "left", y, (-60, 60)),
                  RotatingJoint("b", "left", "coupler", y, (-170, 170), origin=(0, 0, 40)),
                  RotatingJoint("d", "ground", "right", y, (-60, 60), origin=(80, 0, 0))],
                 [Closure("c", "coupler", "right", origin=(80, 0, 40), axis=y)])
