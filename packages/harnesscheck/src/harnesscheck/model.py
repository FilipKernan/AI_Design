"""The wiring of one robot: devices with pins, and the wires between them."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace

from cadcore.joint import RotatingJoint


def _positive(what: str, value) -> None:
    if not (math.isfinite(value) and value > 0):
        raise ValueError(f"{what} is {value}; give a number above 0")


@dataclass(frozen=True)
class Supply:
    name: str
    voltage: float      # V
    max_current: float  # A

    def __post_init__(self):
        _positive(f"{self.name}: voltage", self.voltage)
        _positive(f"{self.name}: max_current", self.max_current)

    @property
    def pins(self) -> tuple[str, ...]:
        return ("+", "-")


@dataclass(frozen=True)
class Load:
    """Anything that draws power. `peak` is the stall or inrush current."""
    name: str
    current: float                 # A, drawn for long
    voltage: tuple[float, float]   # V, the range it works in
    peak: float | None = None      # A
    signals: tuple[str, ...] = ()  # pins that carry no power

    def __post_init__(self):
        if self.peak is None:
            object.__setattr__(self, "peak", self.current)
        object.__setattr__(self, "signals", tuple(self.signals))
        _positive(f"{self.name}: current", self.current)
        _positive(f"{self.name}: peak", self.peak)
        if self.peak < self.current:
            raise ValueError(f"{self.name}: peak is below the continuous current")
        low, high = self.voltage
        if not 0 <= low <= high < math.inf:
            raise ValueError(f"{self.name}: voltage must be a (lowest, highest) range")

    @property
    def pins(self) -> tuple[str, ...]:
        return ("+", "-", *self.signals)


@dataclass(frozen=True)
class Fuse:
    name: str
    rating: float  # A

    def __post_init__(self):
        _positive(f"{self.name}: rating", self.rating)

    @property
    def pins(self) -> tuple[str, ...]:
        return ("in", "out")


@dataclass(frozen=True)
class Connector:
    """A plug or splice. Wires on the same pin are joined."""
    name: str
    pins: tuple[str, ...]
    rating: float  # A per contact, from its datasheet

    def __post_init__(self):
        object.__setattr__(self, "pins", tuple(self.pins))
        _positive(f"{self.name}: rating", self.rating)


@dataclass(frozen=True)
class Wire:
    name: str
    a: str  # "device.pin"
    b: str
    awg: int
    length: float  # mm, as cut
    colour: str = ""
    rated: float = 80.0               # deg C, what the insulation stands
    bundle: str | None = None         # wires with the same name here are tied together
    od: float | None = None           # mm over the insulation
    bend_radius: float | None = None  # mm, the tightest bend where it crosses a joint
    path: tuple[tuple[str, tuple[float, float, float]], ...] = ()  # (link, point with every joint at 0)

    def __post_init__(self):
        object.__setattr__(self, "path", tuple((link, tuple(map(float, point))) for link, point in self.path))
        if type(self.awg) is not int or not 0 <= self.awg <= 40:
            raise ValueError(f"wire {self.name}: awg is {self.awg!r}; give a whole number from 0 to 40")
        _positive(f"wire {self.name}: length", self.length)
        _positive(f"wire {self.name}: rated", self.rated)
        for field in ("od", "bend_radius"):
            if getattr(self, field) is not None:
                _positive(f"wire {self.name}: {field}", getattr(self, field))
        if len(self.path) == 1 or not all(len(p) == 3 and all(map(math.isfinite, p)) for _, p in self.path):
            raise ValueError(f"wire {self.name}: a path needs two or more finite (x, y, z) points")

    @property
    def ends(self) -> tuple[tuple[str, str], tuple[str, str]]:
        return tuple(tuple(end.split(".", 1)) for end in (self.a, self.b))


@dataclass(frozen=True)
class Harness:
    name: str
    devices: tuple
    wires: tuple[Wire, ...]
    joints: tuple[RotatingJoint, ...] = ()
    ambient: float = 30.0  # deg C around the wires
    hottest: float = 55.0  # deg C a wire may reach against printed parts; PLA softens near 60

    def __post_init__(self):
        for field in ("devices", "wires", "joints"):
            object.__setattr__(self, field, tuple(getattr(self, field)))
        if not self.name or any(c in self.name for c in '/\\:*?"<>|') or self.name.startswith("."):
            raise ValueError(f"{self.name!r} can't be a harness name; it names the files written")
        if not (math.isfinite(self.ambient) and math.isfinite(self.hottest) and self.ambient < self.hottest):
            raise ValueError("ambient must be below hottest")
        if not self.wires:
            raise ValueError(f"harness {self.name!r} has no wires, so there is nothing to check")
        for name in (t.name for t in (*self.devices, *self.wires)):
            if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or "--" in name:
                raise ValueError(f"{name!r} can't be a name; use letters, digits, _ and single -")
        for things in ((*self.devices, *self.wires), self.joints):
            names = [t.name for t in things]
            if twice := sorted({n for n in names if names.count(n) > 1}):
                raise ValueError(f"two things share a name: {', '.join(twice)} is there twice")
        pins = {(d.name, p) for d in self.devices for p in d.pins}
        for wire in self.wires:
            for end in wire.ends:
                if end not in pins:
                    raise ValueError(f"wire {wire.name}: there is no pin {'.'.join(end)}")
        if self.joints:
            self._check_links()

    def _check_links(self) -> None:
        links = {link for j in self.joints for link in (j.parent, j.child)}
        children = [j.child for j in self.joints]
        if len(set(children)) != len(children):
            raise ValueError("a link hangs from two joints; give the joints as a tree")
        for wire in self.wires:
            if unknown := {link for link, _ in wire.path} - links:
                raise ValueError(f"wire {wire.name}: no joint has a link named {unknown.pop()!r}")
        for link in links:
            self.chain(link)

    def with_joints(self, joints) -> "Harness":
        return replace(self, joints=tuple(joints))

    def chain(self, link: str) -> list[RotatingJoint]:
        """The joints that move a link, from the root out."""
        by_child = {j.child: j for j in self.joints}
        out = []
        while link in by_child:
            out.insert(0, by_child[link])
            link = by_child[link].parent
            if len(out) > len(by_child):
                raise ValueError("the joints go round in a circle; give them as a tree")
        return out

    def of_type(self, kind) -> list:
        return [d for d in self.devices if isinstance(d, kind)]

    def limit(self, wire: Wire) -> float:
        """The temperature the wire may reach, deg C."""
        return min(wire.rated, self.hottest)
