"""Turning shapes and files into meshes that can be trusted."""
from __future__ import annotations

import trimesh


def sealed(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """The mesh without zero-area triangles, if dropping them closes it. Otherwise unchanged.

    Tessellating a pole or a rounded corner leaves such slivers, which make a valid part look open.
    """
    if mesh.is_watertight:
        return mesh
    cleaned = mesh.copy()
    cleaned.update_faces(cleaned.nondegenerate_faces())
    return cleaned if cleaned.is_watertight else mesh
