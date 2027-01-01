"""Mesh measurements. Units are mm; +Z is the print direction."""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import trimesh
from cadcore.mesh import sealed
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

MESH_TOLERANCE = 0.01  # mm, largest gap between a curved CAD face and its mesh
ANGLE_TOLERANCE = 0.5  # deg, so a face drawn at exactly the limit passes


def to_mesh(part) -> trimesh.Trimesh:
    """Accept a trimesh mesh, a build123d shape or builder, or an STL/3MF/OBJ/PLY/STEP path."""
    if isinstance(part, trimesh.Trimesh):
        return sealed(part.copy())
    if isinstance(part, (str, Path)):
        path = Path(part)
        if not path.is_file():
            raise FileNotFoundError(f"No such file: {path}")
        if path.suffix.lower() not in (".step", ".stp"):
            return sealed(trimesh.load(path, force="mesh"))
        try:
            from build123d import import_step
        except ImportError as e:
            raise ImportError("STEP files need build123d: pip install 'printcheck[cad]'") from e
        part = import_step(str(path))
    part = getattr(part, "part", part)  # BuildPart -> its Part
    if not hasattr(part, "wrapped"):
        raise TypeError(f"Cannot check a {type(part).__name__}")
    from build123d import export_stl

    fd, name = tempfile.mkstemp(suffix=".stl")
    os.close(fd)
    try:
        export_stl(part, name, tolerance=MESH_TOLERANCE, angular_tolerance=0.1)
        return sealed(trimesh.load(name, force="mesh"))
    finally:
        os.unlink(name)


@dataclass
class Region:
    value: float
    location: tuple[float, float, float]
    faces: np.ndarray


def _point(p) -> tuple[float, float, float]:
    return tuple(round(float(v), 2) for v in p)


def is_bridge(mesh: trimesh.Trimesh, faces: np.ndarray, max_span: float) -> bool:
    """True if straight lines of plastic can cross this overhang, held at both ends.

    Seen from above, every sample point needs a line through it that meets a supported
    edge both ways within max_span mm. An edge is supported when the neighbouring
    surface goes down from it, like the top of a wall.
    """
    inside = np.zeros(len(mesh.faces), bool)
    inside[faces] = True
    border = np.flatnonzero(inside[mesh.face_adjacency].sum(axis=1) == 1)
    if not len(border):
        return False
    pairs, ends = mesh.face_adjacency[border], mesh.face_adjacency_edges[border]
    outer_col = (~inside[pairs]).argmax(axis=1)
    apex = mesh.vertices[mesh.face_adjacency_unshared[border, outer_col]]
    a, b = mesh.vertices[ends[:, 0]], mesh.vertices[ends[:, 1]]
    supported = apex[:, 2] < np.minimum(a[:, 2], b[:, 2]) - 1e-4
    if supported.sum() < 2:
        return False
    a, d = a[:, :2], (b - a)[:, :2]
    tri = mesh.triangles[faces][:, :, :2]
    weights = np.array([[1 / 3] * 3, [0.7, 0.15, 0.15], [0.15, 0.7, 0.15], [0.15, 0.15, 0.7]])
    pts = np.einsum("wk,fkc->fwc", weights, tri).reshape(-1, 2)
    pts = pts[np.linspace(0, len(pts) - 1, min(len(pts), 400)).astype(int)]
    length = np.linalg.norm(d, axis=1)
    longest = np.argsort(-length)[:12]
    along = np.arctan2(d[longest, 1], d[longest, 0])
    angles = np.unique(np.round(np.concatenate([along, along + np.pi / 2, np.linspace(0, np.pi, 12, False)]) % np.pi, 4))
    for angle in angles:
        u = np.array([np.cos(angle), np.sin(angle)])
        cross = u[0] * d[:, 1] - u[1] * d[:, 0]
        ok = np.abs(cross) > 1e-6 * np.maximum(length, 1e-9)
        q = a[ok][None] - pts[:, None]  # point -> edge start
        t = (q[..., 0] * d[ok][None, :, 1] - q[..., 1] * d[ok][None, :, 0]) / cross[ok]  # distance along the line
        e = (q[..., 0] * u[1] - q[..., 1] * u[0]) / cross[ok]  # position on the edge, 0 to 1
        hit = (e > -1e-6) & (e < 1 + 1e-6)
        fwd = np.where(hit & (t > 0), t, np.inf)
        back = np.where(hit & (t <= 0), -t, np.inf)
        held = supported[ok]
        if not len(held):
            continue
        good = held[fwd.argmin(1)] & held[back.argmin(1)] & (fwd.min(1) + back.min(1) <= max_span)
        if good.mean() > 0.97:
            return True
    return False


def overhangs(mesh: trimesh.Trimesh, max_angle: float, layer_height: float) -> list[Region]:
    """Connected downward surfaces that lean more than max_angle from vertical, largest first.

    Region.value is the area in mm2. Faces resting on the bed are left out.
    """
    # A wall leaning t deg from vertical and facing down has normal z = -sin(t).
    leaning = mesh.face_normals[:, 2] < -np.sin(np.radians(max_angle + ANGLE_TOLERANCE))
    on_bed = mesh.triangles[:, :, 2].max(axis=1) < mesh.bounds[0, 2] + layer_height / 2
    faces = np.flatnonzero(leaning & ~on_bed)
    if not len(faces):
        return []
    flagged = np.zeros(len(mesh.faces), bool)
    flagged[faces] = True
    pairs = mesh.face_adjacency[flagged[mesh.face_adjacency].all(axis=1)]
    n = len(mesh.faces)
    _, labels = connected_components(coo_matrix((np.ones(len(pairs)), pairs.T), shape=(n, n)), directed=False)
    regions = []
    for label in np.unique(labels[faces]):
        group = faces[labels[faces] == label]
        area = mesh.area_faces[group]
        centre = np.average(mesh.triangles_center[group], axis=0, weights=np.maximum(area, 1e-12))
        nearest = group[np.argmin(np.linalg.norm(mesh.triangles_center[group] - centre, axis=1))]
        flat = len(group) and np.ptp(mesh.triangles[group][:, :, 2]) < 1e-6
        regions.append(Region(float(area.sum()), _point(centre if flat else mesh.triangles_center[nearest]), group))
    return sorted(regions, key=lambda r: -r.value)


@dataclass
class Thickness:
    points: np.ndarray
    values: np.ndarray  # mm
    upright: np.ndarray  # True for walls, False for floors and ceilings
    spacing: float  # mm between samples

    def minimum(self, upright: bool) -> float | None:
        v = self.values[self.upright == upright]
        return float(v.min()) if len(v) else None

    def thin_regions(self, upright: bool, limit: float) -> list[Region]:
        """Clusters of samples under limit, thinnest first."""
        idx = np.flatnonzero((self.upright == upright) & (self.values < limit - 2 * MESH_TOLERANCE))
        if not len(idx):
            return []
        pairs = cKDTree(self.points[idx]).query_pairs(max(4 * self.spacing, 2 * limit), output_type="ndarray")
        n = len(idx)
        _, labels = connected_components(coo_matrix((np.ones(len(pairs)), pairs.T), shape=(n, n)), directed=False)
        out = []
        for label in np.unique(labels):
            group = idx[labels == label]
            worst = group[np.argmin(self.values[group])]
            out.append(Region(float(self.values[worst]), _point(self.points[worst]), group))
        return sorted(out, key=lambda r: r.value)


def thickness(mesh: trimesh.Trimesh, samples_per_mm2: float = 0.5, max_samples: int = 60_000) -> Thickness:
    """Measure material thickness by casting rays straight inward from the surface.

    Only hits on a roughly parallel opposite face count, so the edge of a wedge or a
    chamfer isn't mistaken for a thin wall.
    """
    count = int(np.clip(mesh.area * samples_per_mm2, 4_000, max_samples))
    points, faces = trimesh.sample.sample_surface(mesh, count, seed=0)
    points = np.vstack([points, mesh.triangles_center[:max_samples]])  # small faces get one sample each
    faces = np.concatenate([faces, np.arange(len(mesh.faces))[:max_samples]])
    normals = mesh.face_normals[faces]
    skin = 1e-3
    hits, rays, hit_faces = mesh.ray.intersects_location(points - normals * skin, -normals, multiple_hits=False)
    t = np.einsum("ij,ij->i", points[rays] - hits, normals[rays])
    opposed = np.einsum("ij,ij->i", normals[rays], mesh.face_normals[hit_faces]) < -np.cos(np.radians(30))
    good = opposed & (t > 5 * skin)
    rays, t = rays[good], t[good]
    middle = points[rays] - normals[rays] * t[:, None] / 2
    upright = np.abs(normals[rays][:, 2]) < np.sin(np.radians(45))
    return Thickness(middle, t, upright, float(np.sqrt(mesh.area / count)))


def clear_spot(w: float, d: float, volume, excluded) -> tuple[float, float] | None:
    """The lower-left corner at which a w by d rectangle lies on the bed clear of the excluded areas."""
    x, y, _ = volume
    eps = 1e-6
    if w > x + eps or d > y + eps:
        return None
    # Try the middle first, then each bed corner.
    for px, py in (((x - w) / 2, (y - d) / 2), (x - w, y - d), (0, y - d), (x - w, 0), (0, 0)):
        if not any(px < b[2] - eps and px + w > b[0] + eps and py < b[3] - eps and py + d > b[1] + eps for b in excluded):
            return float(px), float(py)
    return None


def bed_placement(mesh: trimesh.Trimesh, volume, excluded) -> tuple[bool, float | None, list[tuple[str, float]]]:
    """Return (fits, rotation about Z in deg, [(axis, excess mm)]) for the part's current way up."""
    x, y, z = volume
    try:
        outline = trimesh.convex.hull_points(mesh.vertices[:, :2])
    except Exception:
        outline = mesh.vertices[:, :2]
    eps = 1e-6
    height_over = float(mesh.extents[2] - z)
    for angle in (0, 90, *range(1, 90), *range(91, 180)):
        a = np.radians(angle)
        w, d = np.ptp(outline @ np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]]), axis=0)
        if clear_spot(w, d, volume, excluded) is not None:
            return height_over <= eps, float(angle), [("Z", height_over)] if height_over > eps else []
    excess = [(n, float(e - v)) for n, e, v in zip("XYZ", mesh.extents, volume) if e - v > eps]
    return False, None, excess


@dataclass
class Orientation:
    rotation: tuple[float, float, float]  # deg about X, then Y, then Z (fixed axes)
    matrix: np.ndarray
    support_volume: float  # mm3, overhang area x height above the bed: a rough estimate
    bed_contact: float  # mm2


def support_volume(mesh, max_angle: float, layer_height: float, max_bridge: float) -> float:
    total = 0.0
    for r in overhangs(mesh, max_angle, layer_height):
        if not is_bridge(mesh, r.faces, max_bridge):
            shadow = mesh.area_faces[r.faces] * -mesh.face_normals[r.faces][:, 2]
            total += float((shadow * (mesh.triangles_center[r.faces][:, 2] - mesh.bounds[0, 2])).sum())
    return total


def _measure(mesh, matrix, max_angle, layer_height, max_bridge) -> Orientation:
    turned = mesh.copy()
    turned.apply_transform(matrix)
    base = (turned.face_normals[:, 2] < -0.999) & (
        turned.triangles[:, :, 2].max(axis=1) < turned.bounds[0, 2] + layer_height / 2
    )
    angles = np.degrees(trimesh.transformations.euler_from_matrix(matrix, "sxyz"))
    return Orientation(tuple(round(float(v), 1) + 0.0 for v in angles), matrix,
                       support_volume(turned, max_angle, layer_height, max_bridge), float(turned.area_faces[base].sum()))


def orientations(mesh, volume, excluded, max_angle, layer_height, max_bridge, limit: int = 24) -> list[Orientation]:
    """The current orientation first, then other stable ways up that fit, least support first."""
    current = _measure(mesh, np.eye(4), max_angle, layer_height, max_bridge)
    hull = mesh.convex_hull
    order = np.argsort(-hull.facets_area)[:limit] if len(hull.facets) else []
    normals = [hull.facets_normal[i] for i in order] + [v for v in np.vstack([np.eye(3), -np.eye(3)])]
    found, seen = [], [np.array([0, 0, -1.0])]
    for n in normals:
        if any(n @ s > 0.9999 for s in seen):
            continue
        seen.append(n)
        matrix = trimesh.geometry.align_vectors(n, [0, 0, -1])
        turned = mesh.copy()
        turned.apply_transform(matrix)
        o = _measure(mesh, matrix, max_angle, layer_height, max_bridge)
        base = turned.vertices[turned.vertices[:, 2] < turned.bounds[0, 2] + 0.05][:, :2]
        x, y = turned.center_mass[:2]
        stable = len(base) >= 3 and (base.min(0) <= (x, y)).all() and (base.max(0) >= (x, y)).all()
        if stable and o.bed_contact >= 0.25 * max(current.bed_contact, 40) and bed_placement(turned, volume, excluded)[0]:
            found.append(o)
    return [current] + sorted(found, key=lambda o: (round(o.support_volume, 1), -o.bed_contact))
