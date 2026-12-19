"""Compare a product photo with the painted and textured GLBs from generate_3d."""
import argparse
from pathlib import Path


def mesh_rgb(visual):
    """Read the two SaveGLB layouts before lighting, on the same 0–255 scale."""
    import numpy as np

    material = getattr(visual, "material", None)
    if material is None:
        raise ValueError("expected a SaveGLB material")
    factor = getattr(material, "baseColorFactor", None)
    if factor is not None and not np.all(np.asarray(factor) == 255):
        raise ValueError("expected an untinted SaveGLB material")
    texture = getattr(material, "baseColorTexture", None)
    colors = visual.vertex_attributes.get("color")
    if colors is not None and texture is None:
        # Invert ComfyUI PaintMesh's pow(sRGB, 2.2) for linear COLOR_0.
        return "paint", np.clip(colors[:, :3], 0, 1) ** (1 / 2.2) * 255
    if colors is not None or texture is None or visual.uv is None:
        raise ValueError("expected vertex paint or a UV base colour texture")
    # Trimesh flips glTF's V axis. Sample the embedded PNG once per vertex,
    # excluding unused atlas space, with no gamma change or PBR lighting.
    w, h = texture.size
    if not np.isfinite(visual.uv).all() or np.any((visual.uv < 0) | (visual.uv > 1)):
        raise ValueError("expected finite UV coordinates in the unit square")
    u, v = visual.uv.T
    x = np.clip((u * w).astype(int), 0, w - 1)
    y = np.clip(((1 - v) * h).astype(int), 0, h - 1)
    return "texture", np.asarray(texture.convert("RGB"))[y, x]


def samples(path):
    import numpy as np
    from PIL import Image

    if path.suffix.lower() != ".glb":
        with Image.open(path) as src:
            return "photo", np.asarray(src.convert("RGB")).reshape(-1, 3)
    import trimesh

    scene = trimesh.load(path, force="scene", process=False, allow_remote=False)
    if len(scene.geometry) != 1:
        raise ValueError("expected a single SaveGLB mesh")
    return mesh_rgb(next(iter(scene.geometry.values())).visual)


def summary(rgb):
    import numpy as np

    rgb = np.asarray(rgb, dtype=np.float32)
    if not len(rgb) or not np.isfinite(rgb).all():
        raise ValueError("no samples or non-finite colour")
    peak = rgb.max(axis=1)
    span = peak - rgb.min(axis=1)
    saturation = np.divide(span, peak, out=np.zeros_like(span), where=peak > 0)
    median = ", ".join(f"{v:.1f}" for v in np.median(rgb, axis=0))
    return (f"n={len(rgb)}  median RGB=({median})  median saturation={np.median(saturation):.1%}"
            f"  channel spread > 50={np.mean(span > 50):.2%}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="RGB photos or trusted local SaveGLB files")
    for path in parser.parse_args().paths:
        kind, rgb = samples(path)
        print(f"{path.name} ({kind})  {summary(rgb)}")
