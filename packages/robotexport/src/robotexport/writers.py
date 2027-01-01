"""One class for each file format. Every link frame is at its joint, with axes along the world's."""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET

import numpy as np
import yaml

from .model import Robot, mass_properties

PLACEHOLDER_EFFORT, PLACEHOLDER_VELOCITY = 10.0, 10.0  # N m and rad/s, used only when the robot gives none


def _n(values) -> str:
    return " ".join(f"{float(v) + 0.0:.12g}" for v in values)


def _limits(joint) -> tuple[str, str]:
    return tuple(_n([math.radians(v)]) for v in joint.limits)


def _xml(root: ET.Element) -> str:
    ET.indent(root)
    return ET.tostring(root, encoding="unicode") + "\n"


def _sub(parent: ET.Element, tag: str, text: str | None = None, **attributes) -> ET.Element:
    element = ET.SubElement(parent, tag, {k.rstrip("_"): v for k, v in attributes.items()})
    element.text = text
    return element


class Writer:
    """A file format. Adding a format adds a subclass."""
    ending = ""

    def files(self, robot: Robot) -> dict[str, str]:
        """File name to content."""
        return {f"{robot.name}.{self.ending}": self.write(robot)}

    def write(self, robot: Robot) -> str:
        raise NotImplementedError


class UrdfWriter(Writer):
    ending = "urdf"

    def files(self, robot):
        out = super().files(robot)
        if robot.closures:
            out[f"{robot.name}.loops.yaml"] = self.loops(robot)
        return out

    def loops(self, robot) -> str:
        """The connections URDF can't hold: two points along each hinge, in both links' frames, in m."""
        rows = []
        for c in robot.closures:
            axis = np.asarray(c.axis, float) / np.linalg.norm(c.axis)
            points = [np.asarray(c.origin, float) / 1000 + side * 0.01 * axis for side in (-1, 1)]
            local = lambda name: [[round(float(v), 12) + 0.0 for v in p - robot.origin(name)] for p in points]
            rows.append({"name": c.name, "type": "hinge", "link_a": c.link_a, "link_b": c.link_b,
                         "axis": [float(v) for v in axis], "limits": [float(v) for v in c.limits], "points_in_a": local(c.link_a),
                         "points_in_b": local(c.link_b)})
        return yaml.safe_dump({"loops": rows}, sort_keys=False)

    def write(self, robot):
        root = ET.Element("robot", name=robot.name)
        for link, _ in robot.tree:
            mass, centre, inertia = mass_properties(link)
            element = _sub(root, "link", name=link.name)
            inertial = _sub(element, "inertial")
            _sub(inertial, "origin", xyz=_n(centre - robot.origin(link.name)), rpy="0 0 0")
            _sub(inertial, "mass", value=_n([mass]))
            _sub(inertial, "inertia", **{key: _n([inertia[i, j]]) for key, i, j in (
                ("ixx", 0, 0), ("ixy", 0, 1), ("ixz", 0, 2), ("iyy", 1, 1), ("iyz", 1, 2), ("izz", 2, 2))})
            for tag in ("visual", "collision"):
                shown = _sub(element, tag)
                _sub(shown, "origin", xyz=_n(-robot.origin(link.name)), rpy="0 0 0")
                _sub(_sub(shown, "geometry"), "mesh", filename=f"meshes/{robot.name}/{link.name}.stl")
        for _, joint in robot.tree[1:]:
            element = _sub(root, "joint", name=joint.name, type="revolute")
            _sub(element, "parent", link=joint.parent)
            _sub(element, "child", link=joint.child)
            _sub(element, "origin", xyz=_n(robot.origin(joint.child) - robot.origin(joint.parent)), rpy="0 0 0")
            _sub(element, "axis", xyz=_n(np.asarray(joint.axis, float) / np.linalg.norm(joint.axis)))
            lower, upper = _limits(joint)
            _sub(element, "limit", lower=lower, upper=upper, effort=_n([robot.effort or PLACEHOLDER_EFFORT]),
                 velocity=_n([robot.velocity or PLACEHOLDER_VELOCITY]))
        return _xml(root)


class MjcfWriter(Writer):
    ending = "xml"

    def write(self, robot):
        root = ET.Element("mujoco", model=robot.name)
        _sub(root, "compiler", angle="radian", meshdir=f"meshes/{robot.name}")
        asset = _sub(root, "asset")
        bodies = {}
        world = _sub(root, "worldbody")
        for link, joint in robot.tree:
            # Meshes are written in world positions, so each geom is shifted back by its link's origin.
            _sub(asset, "mesh", name=link.name, file=f"{link.name}.stl")
            parent, above = (bodies[joint.parent], robot.origin(joint.parent)) if joint else (world, np.zeros(3))
            body = bodies[link.name] = _sub(parent, "body", name=link.name, pos=_n(robot.origin(link.name) - above))
            mass, centre, inertia = mass_properties(link)
            _sub(body, "inertial", pos=_n(centre - robot.origin(link.name)), mass=_n([mass]),
                 fullinertia=_n(inertia[i, j] for i, j in ((0, 0), (1, 1), (2, 2), (0, 1), (0, 2), (1, 2))))
            if joint:
                _sub(body, "joint", name=joint.name, type="hinge", limited="true", range=" ".join(_limits(joint)),
                     axis=_n(np.asarray(joint.axis, float) / np.linalg.norm(joint.axis)))
            _sub(body, "geom", type="mesh", mesh=link.name, pos=_n(-robot.origin(link.name)))
        # Jointed parts touch by design, and their convex hulls would jam each other.
        contact = _sub(root, "contact")
        for a, b in [(j.parent, j.child) for j in robot.joints] + [(c.link_a, c.link_b) for c in robot.closures]:
            _sub(contact, "exclude", body1=a, body2=b)
        if robot.closures:
            equality = _sub(root, "equality")
            for c in robot.closures:
                axis = np.asarray(c.axis, float) / np.linalg.norm(c.axis)
                for i, side in enumerate((-1, 1)):  # two points on the axis make a hinge
                    anchor = np.asarray(c.origin, float) / 1000 + side * 0.01 * axis - robot.origin(c.link_a)
                    _sub(equality, "connect", name=f"{c.name}_{i}", body1=c.link_a, body2=c.link_b, anchor=_n(anchor))
        return _xml(root)


class SdfWriter(Writer):
    ending = "sdf"

    def write(self, robot):
        root = ET.Element("sdf", version="1.9")
        model = _sub(root, "model", name=robot.name)
        fixed = _sub(model, "joint", name=f"{robot.root.name}_to_world", type="fixed")
        _sub(fixed, "parent", "world")
        _sub(fixed, "child", robot.root.name)
        for link, _ in robot.tree:
            mass, centre, inertia = mass_properties(link)
            element = _sub(model, "link", name=link.name)
            _sub(element, "pose", _n([*robot.origin(link.name), 0, 0, 0]))
            inertial = _sub(element, "inertial")
            _sub(inertial, "pose", _n([*(centre - robot.origin(link.name)), 0, 0, 0]))
            _sub(inertial, "mass", _n([mass]))
            entries = _sub(inertial, "inertia")
            for key, i, j in (("ixx", 0, 0), ("ixy", 0, 1), ("ixz", 0, 2), ("iyy", 1, 1), ("iyz", 1, 2), ("izz", 2, 2)):
                _sub(entries, key, _n([inertia[i, j]]))
            for tag in ("visual", "collision"):
                shown = _sub(element, tag, name=f"{link.name}_{tag}")
                _sub(shown, "pose", _n([*(-robot.origin(link.name)), 0, 0, 0]))
                _sub(_sub(_sub(shown, "geometry"), "mesh"), "uri", f"meshes/{robot.name}/{link.name}.stl")
        hinges = [(j.name, j.parent, j.child, np.asarray(j.origin, float) / 1000, j) for _, j in robot.tree[1:]]
        hinges += [(c.name, c.link_a, c.link_b, np.asarray(c.origin, float) / 1000, c) for c in robot.closures]
        for name, parent, child, at, joint in hinges:
            element = _sub(model, "joint", name=name, type="revolute")
            _sub(element, "pose", _n([*(at - robot.origin(child)), 0, 0, 0]))  # in the child's frame
            _sub(element, "parent", parent)
            _sub(element, "child", child)
            axis = _sub(element, "axis")
            _sub(axis, "xyz", _n(np.asarray(joint.axis, float) / np.linalg.norm(joint.axis)))
            limit = _sub(axis, "limit")
            for tag, value in zip(("lower", "upper"), _limits(joint)):
                _sub(limit, tag, value)
        return _xml(root)


WRITERS = (UrdfWriter, MjcfWriter, SdfWriter)
