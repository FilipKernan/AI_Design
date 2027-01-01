# robotexport

Writes a jointed set of parts as URDF, MJCF (MuJoCo) and SDF, with STL meshes in metres and mass and inertia
from each link's material.

## Install

Python 3.12 or newer. From this folder: `pip install ../cadcore .` (`cadcore` isn't on PyPI, so install it by path).

## Use

```python
from cadcore.joint import RotatingJoint
from robotexport.model import Link, Robot

robot = Robot("arm",
              [Link("base", [base], density=1.24), Link("upper", [upper, hub], density=1.24, measured_mass=31.5)],
              [RotatingJoint("shoulder", "base", "upper", axis=(0, 0, 1), limits=(-90, 90))],
              effort=1.5, velocity=6)
```

    uv run robotexport arm.py -o out     # exit 0 written, 1 refused, 2 couldn't run

- Parts (build123d shapes or trimesh meshes) are given in mm where they sit with every joint at 0.
- `density` is g/cm³. `measured_mass` (g) scales mass and inertia to your real print.
- Files are `<robot>.urdf`, `.xml`, `.sdf` and `meshes/<robot>/<link>.stl`. A link may have up to 200,000 triangles.
- Parts of one link that overlap are counted twice in its mass.
- The joints form a tree with one root, which is fixed to the world in MJCF and SDF.

## Closed loops

Give the extra hinge as a `Closure`. MJCF holds it as two `connect` constraints and SDF as one more joint.
URDF can't, so it is left out, listed in `<name>.loops.yaml`, and always warned about.

## Why not sw2robot

The spec asked to try [sw2robot](https://pypi.org/project/sw2robot/) (0.5.31) first. It exports SolidWorks or
STEP assemblies to URDF and MuJoCo, and infers joints from geometry. We found no SDF export in its docs or
source, which the spec's four-bar test needs, and this stack already knows its joints exactly.

## Not checked

- Opening the files in RViz or Gazebo. The tests load URDF and MJCF in MuJoCo, and only parse the SDF.
- Sliding and fixed joints are not supported; put rigidly joined parts in one `Link`.
