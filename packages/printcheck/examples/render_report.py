"""Draw a part with its printability problems coloured in. Needs matplotlib."""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
from scipy.spatial import cKDTree

from motor_bracket import bracket
from printcheck.geometry import is_bridge, overhangs, thickness, to_mesh

GREY, RED, ORANGE = np.array([0.72, 0.75, 0.79]), np.array([0.86, 0.2, 0.18]), np.array([0.96, 0.6, 0.1])


def draw(ax, part, title, wall_limit=0.8):
    mesh = to_mesh(part).subdivide_to_size(2.5)
    colour = np.tile(GREY, (len(mesh.faces), 1))
    for region in overhangs(mesh, 45, 0.2):
        if is_bridge(mesh, region.faces, 10):
            continue
        colour[region.faces] = RED
    t = thickness(mesh)
    thin = t.points[t.upright & (t.values < wall_limit - 0.02)]
    if len(thin):
        near = cKDTree(thin).query(mesh.triangles_center)[0] < 0.95
        colour[near & (np.abs(mesh.face_normals[:, 0]) > 0.9)] = ORANGE
    light = np.array([-0.45, -0.75, 0.25]) / np.linalg.norm([-0.45, -0.75, 0.25])
    shade = 0.78 + 0.22 * np.clip(mesh.face_normals @ light, 0, 1)
    rgb = np.clip(colour * shade[:, None], 0, 1)
    ax.add_collection3d(Poly3DCollection(mesh.triangles, facecolors=rgb, edgecolors=rgb, linewidths=0.2))
    lo, hi = mesh.bounds
    ax.set(xlim=(lo[0], hi[0]), ylim=(lo[1], hi[1]), zlim=(lo[2], hi[2]))
    ax.set_box_aspect(hi - lo, zoom=1.05)
    ax.view_init(elev=-14, azim=-62)
    ax.set_proj_type("persp", focal_length=0.6)
    ax.set_axis_off()
    ax.set_title(title, fontsize=13)


fig, axes = plt.subplots(1, 2, figsize=(11, 5.6), subplot_kw={"projection": "3d"})
draw(axes[0], bracket(), "First draft: 689 mm² overhang, 0.6 mm ribs")
draw(axes[1], bracket(rib=2.0, gusset=True), "After fixes: 88 mm² overhang, 2.0 mm ribs")
fig.legend(handles=[Patch(color=RED, label="Overhang, may need support"), Patch(color=ORANGE, label="Wall too thin")],
           loc="lower center", ncol=2, frameon=False, fontsize=11)
fig.subplots_adjust(left=0, right=1, top=0.92, bottom=0.08, wspace=0)
fig.savefig("bracket_check.png", dpi=140, facecolor="white")
