"""Review a masked photo projected onto the visible surface of a textured GLB."""
import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import gpu  # noqa: E402


def bounds(mask):
    rows = np.flatnonzero(mask.any(axis=1))
    cols = np.flatnonzero(mask.any(axis=0))
    if not len(rows):
        raise ValueError("empty foreground")
    return np.s_[rows.min():rows.max() + 1, cols.min():cols.max() + 1]


def align(photo, mask, depth):
    """Fit foreground boxes independently in X and Y. Exclude background RGB when resizing."""
    if photo.shape[:2] != mask.shape:
        raise ValueError("mask must match the photo dimensions")
    src = bounds(mask >= 128)
    dst = bounds(depth > 0)
    h, w = depth[dst].shape
    cutout = Image.fromarray(photo[src])
    cutout.putalpha(Image.fromarray(mask[src]))
    rgba = np.zeros((*depth.shape, 4), dtype=np.uint8)
    rgba[dst] = cutout.resize((w, h), Image.Resampling.BILINEAR)
    return rgba


def facing(depth, row, col, focal, distance, radians):
    """Test whether the target depth surface also faces the source camera."""
    # Use the closer depth neighbour on each axis to avoid slopes across gaps.
    d = depth[row, col]
    pad = np.pad(depth, 1)

    def slope(axis):
        dy, dx = axis
        before = pad[row + 1 - dy, col + 1 - dx]
        after = pad[row + 1 + dy, col + 1 + dx]
        return np.where(abs(before - d) < abs(after - d), d - before, after - d)

    du, dv = slope((0, 1)), slope((1, 0))
    cy, cx = (np.array(depth.shape) - 1) / 2
    # Normal from the two tangent vectors of the unprojected depth map.
    nx = focal * du
    nz = d - (col - cx) * du - (row - cy) * dv
    # Dot with the direction from the surface to the source camera.
    return d * d + distance * (-np.sin(radians) * nx + (np.cos(radians) - 1) * nz) > 0


def project(base, depth, reference, source_depth, yaw, focal, distance):
    """Back-project target pixels and test their visibility in the source camera."""
    # Cameras orbit around the source camera's up axis. Image Y points down,
    # camera Z points towards the eye. Depth is positive along the viewing ray's Z axis.
    row, col = np.nonzero(depth > 0)
    cy, cx = (np.array(depth.shape) - 1) / 2
    d = depth[row, col]
    x = (col - cx) * d / focal
    z = distance - d
    a = np.radians(yaw)
    source_x = np.cos(a) * x + np.sin(a) * z
    source_d = distance + np.sin(a) * x - np.cos(a) * z
    sx = cx + focal * source_x / source_d
    sy = cy + (row - cy) * d / source_d
    u = np.rint(sx).astype(int)
    v = np.rint(sy).astype(int)
    inside = (u >= 0) & (v >= 0) & (u < source_depth.shape[1]) & (v < source_depth.shape[0]) & (source_d > 0)
    inside &= facing(depth, row, col, focal, distance, a)
    u, v = u[inside], v[inside]
    # Depth tolerances in world units corresponding to one output pixel.
    # Fall back to nearest at a jump of ten pixels or more.
    du, dv = sx[inside] - u, sy[inside] - v
    x1 = np.clip(u + np.sign(du).astype(int), 0, depth.shape[1] - 1)
    y1 = np.clip(v + np.sign(dv).astype(int), 0, depth.shape[0] - 1)
    du, dv = abs(du), abs(dv)
    nearest = source_depth[v, u]
    horizontal = source_depth[v, x1]
    vertical = source_depth[y1, u]
    diagonal = source_depth[y1, x1]
    interpolated = ((1 - dv) * ((1 - du) * nearest + du * horizontal)
                    + dv * ((1 - du) * vertical + du * diagonal))
    spread = np.ptp([nearest, horizontal, vertical, diagonal], axis=0)
    sampled = np.where(spread < 10 * nearest / focal, interpolated, nearest)
    visible = ((reference[v, u, 3] >= 128) & (nearest > 0)
               & (np.abs(sampled - source_d[inside]) <= source_d[inside] / focal))
    target = row[inside][visible], col[inside][visible]
    result = base.copy()
    result[target] = reference[v[visible], u[visible], :3]
    covered = np.zeros(depth.shape, dtype=bool)
    covered[target] = True
    return result, covered


def seam_report(base, projected, foreground, covered):
    """Compare the same adjacent RGB samples where the projection ends."""
    pairs = 0
    totals = np.zeros(2)
    for axis in (0, 1):
        boundary = np.diff(covered, axis=axis) & ~np.diff(foreground, axis=axis)
        pairs += np.count_nonzero(boundary)
        for i, image in enumerate((base, projected)):
            delta = np.diff(image.astype(np.int16), axis=axis)
            totals[i] += np.abs(delta[boundary]).sum()
    if not pairs:
        return "no internal boundary"
    before, after = totals / (3 * pairs)
    return f"{pairs} boundary pairs, mean channel step {before:.2f} -> {after:.2f}"


def review(mesh, photo, mask, out, elevation):
    if mesh.suffix.lower() != ".glb" or not mesh.is_file():
        raise ValueError("provide a local textured GLB")
    import pyrender
    import trimesh

    model = trimesh.load(mesh, force="scene", process=False, allow_remote=False)
    if model.is_empty or not np.isfinite(model.scale) or model.scale <= 0:
        raise ValueError("empty or invalid mesh")
    if any(getattr(getattr(g.visual, "material", None), "baseColorTexture", None) is None
           for g in model.geometry.values()):
        raise ValueError("expected a textured base colour")
    model.apply_translation(-model.bounds.mean(axis=0))
    model.apply_scale(2 / model.scale)
    scene = pyrender.Scene.from_trimesh_scene(model, bg_color=[1.] * 4)
    size, distance = 1024, 3.1
    yfov = 2 * np.arcsin(1.04 / distance)
    focal = size / (2 * np.tan(yfov / 2))
    camera = scene.add(pyrender.PerspectiveCamera(yfov=yfov))
    tilt = trimesh.transformations.rotation_matrix(np.radians(-elevation), [1, 0, 0])
    with Image.open(photo) as image:
        rgb = np.asarray(image.convert("RGB"))
    with Image.open(mask) as image:
        alpha = np.asarray(image.convert("L"))
    out.mkdir(parents=True, exist_ok=False)
    with gpu.model_turn():
        renderer = pyrender.OffscreenRenderer(size, size)
        try:
            for yaw in (0, 30, 60, 180, 300, 330):
                pose = tilt @ trimesh.transformations.rotation_matrix(np.radians(yaw), [0, 1, 0])
                pose[:3, 3] = pose[:3, 2] * distance
                scene.set_pose(camera, pose)
                base, depth = renderer.render(scene, flags=pyrender.RenderFlags.FLAT)
                if yaw == 0:
                    source_depth = depth.copy()
                    reference = align(rgb, alpha, source_depth)
                    Image.fromarray(reference).save(out / "reference.png")
                projected, covered = project(base, depth, reference, source_depth, yaw, focal, distance)
                fraction = covered.sum() / np.count_nonzero(depth)
                seams = seam_report(base, projected, depth > 0, covered)
                print(f"{yaw:03}  photo coverage {fraction:.2%}, {seams}")
                # Black background, grey unverified surface, white photo samples.
                status = np.where(covered, 255, np.where(depth > 0, 96, 0)).astype(np.uint8)
                Image.fromarray(status).save(out / f"coverage-{yaw:03}.png")
                Image.fromarray(base).save(out / f"base-{yaw:03}.png")
                Image.fromarray(projected).save(out / f"projected-{yaw:03}.png")
        finally:
            renderer.delete()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mesh", type=Path, help="trusted local textured SaveGLB")
    parser.add_argument("photo", type=Path)
    parser.add_argument("mask", type=Path, help="white foreground on black, same dimensions as photo")
    parser.add_argument("out", type=Path, help="new review directory")
    parser.add_argument("--elevation", type=float, default=0, help="degrees above the front (+Z) view")
    args = parser.parse_args()
    review(args.mesh, args.photo, args.mask, args.out, args.elevation)
