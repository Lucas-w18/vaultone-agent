"""Make a square orbit and four review stills from a trusted local GLB."""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import gpu  # noqa: E402


def views():
    """One loop at 24 fps, without repeating the opening frame."""
    return range(0, 360, 3)


def render(source, out, ffmpeg):
    if source.suffix.lower() != ".glb" or not source.is_file():
        raise ValueError("provide a local GLB")
    ff = shutil.which(ffmpeg)
    if not ff:
        raise ValueError("ffmpeg not found")
    import numpy as np
    import pyrender
    import trimesh
    from PIL import Image

    with gpu.model_turn():
        model = trimesh.load(source, force="scene", allow_remote=False)
        if model.is_empty or not np.isfinite(model.scale) or model.scale <= 0:
            raise ValueError("empty or invalid mesh")
        # Fit the bounding sphere at every yaw, independent of input units.
        center = model.bounds.mean(axis=0)
        model.apply_translation(-center)
        model.apply_scale(2 / model.scale)
        scene = pyrender.Scene.from_trimesh_scene(
            model, ambient_light=[.48] * 3, bg_color=[1.] * 4)
        camera = scene.add(pyrender.PerspectiveCamera(yfov=np.radians(40)))
        light = scene.add(pyrender.DirectionalLight(intensity=2.4))
        out.mkdir(parents=True, exist_ok=False)
        renderer = pyrender.OffscreenRenderer(1024, 1024)
        try:
            for index, degree in enumerate(views()):
                angle = np.radians(degree)
                z = np.array([np.sin(angle), .21, np.cos(angle)])
                z /= np.linalg.norm(z)
                x = np.array([np.cos(angle), 0., -np.sin(angle)])
                pose = np.eye(4)
                pose[:3, :3] = np.column_stack((x, np.cross(z, x), z))
                pose[:3, 3] = z * 3.1
                scene.set_pose(camera, pose)
                scene.set_pose(light, pose)
                pixels, _ = renderer.render(scene)
                still = Image.fromarray(pixels)
                still.save(out / f"view-{index:03}.jpg", quality=94)
                if degree % 90 == 0:
                    still.save(out / f"angle-{degree:03}.png")
        finally:
            renderer.delete()
        subprocess.run([ff, "-v", "error", "-n", "-framerate", "24", "-pattern_type",
                        "sequence", "-i", "view-%03d.jpg", "-pix_fmt", "yuv420p",
                        "-c:v", "libx264", "-crf", "16", "-metadata",
                        "comment=AI-generated 3D preview, verify unseen surfaces",
                        "-movflags", "+faststart", "orbit.mp4"], cwd=out, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    render(args.source, args.out, args.ffmpeg)
