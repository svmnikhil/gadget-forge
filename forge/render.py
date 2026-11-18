"""Evidence renders: shaded views of the built cover and tray, written next to the artefacts.

These exist for the reviewer. A render can raise suspicion; only a code check can fail a gate, so
rendering is best-effort: if the plotting stack is missing, the gate still runs and the evidence
simply says why there are no pictures.
"""
import math
from pathlib import Path


def _load(path):
    import trimesh
    m = trimesh.load(str(path), force="mesh")
    return m


def _show(ax, meshes, elev, azim, np, Poly3DCollection):
    allv = np.vstack([m.vertices for m, _ in meshes])
    for m, colour in meshes:
        n = m.face_normals
        light = np.array([0.3, -0.5, 0.8])
        shade = 0.45 + 0.55 * np.clip(n @ light, 0, 1)
        ax.add_collection3d(Poly3DCollection(m.vertices[m.faces], facecolors=np.outer(shade, np.array(colour)),
                                             edgecolors="none"))
    lo, hi = allv.min(0), allv.max(0)
    c, r = (lo + hi) / 2, (hi - lo).max() / 2
    ax.set_xlim(c[0] - r, c[0] + r)
    ax.set_ylim(c[1] - r, c[1] + r)
    ax.set_zlim(c[2] - r, c[2] + r)
    ax.view_init(elev, azim)
    ax.set_axis_off()


def cover_views(cover_stl, tray_stl, out_dir):
    """Four views: exploded, closed front, hinge side, underside. Returns the files written, or []."""
    try:
        import numpy as np
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from mpl_toolkits.mplot3d.art3d import Poly3DCollection
        cover, tray = _load(cover_stl), _load(tray_stl)
    except Exception as e:
        (Path(out_dir) / "renders-unavailable.txt").parent.mkdir(parents=True, exist_ok=True)
        (Path(out_dir) / "renders-unavailable.txt").write_text(f"no renders: {type(e).__name__}: {e}\n")
        return []
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    lift = cover.copy()
    lift.apply_translation([0, 0, tray.extents[2] + cover.extents[2] + 12])
    teal, amber = (0.2, 0.6, 0.55), (0.85, 0.55, 0.2)
    views = [("exploded", [(tray, teal), (lift, amber)], 26, -55),
             ("closed-front", [(tray, teal), (cover, amber)], 22, -125),
             ("hinge-side", [(tray, teal), (cover, amber)], 14, 20),
             ("underside", [(cover, amber)], -42, -60)]
    files = []
    for name, meshes, elev, azim in views:
        fig = plt.figure(figsize=(5.4, 4.2))
        ax = fig.add_subplot(projection="3d")
        _show(ax, meshes, elev, azim, np, Poly3DCollection)
        ax.set_title(name, fontsize=9)
        f = out / f"{name}.png"
        fig.tight_layout()
        fig.savefig(f, dpi=70)
        plt.close(fig)
        files.append(f)
    return files
