"""Identify the product files named in a saved make_ad scene, without running the workflow."""

import argparse
import json
import re
from pathlib import Path

from PIL import Image


def references(scene: Path) -> list[str]:
    """Follow the image inputs to Ideogram or Qwen, ignoring disconnected loaders."""
    with Image.open(scene) as image:
        graph = json.loads(image.info["prompt"])
    if "refl" in graph:
        node, kind, prefix = "refl", "ReferenceMultiLatent", "images.image"
    else:
        node, kind, prefix = "pos0", "TextEncodeQwenImageEditPlus", "image"
    if graph[node]["class_type"] != kind:
        raise ValueError("unknown scene workflow")

    def follow(link, expected):
        name, port = link
        if port != 0 or graph[name]["class_type"] != expected:
            raise ValueError("unknown reference path")
        return graph[name]["inputs"]["image"]

    names = []
    for key, link in graph[node]["inputs"].items():
        if key.startswith(prefix):
            load = follow(link, "ImageScaleToTotalPixels")
            names.append(follow(load, "LoadImage"))
    # A repair uses the rejected scene first and the product second. Only return
    # filenames constructed locally. PNG metadata is untrusted.
    job = scene.parent.name
    primary = [job + suffix for suffix in (".png", "-cut.png", "-alone.png") if job + suffix in names]
    if len(primary) != 1:
        raise ValueError("no unique product reference")
    return primary + [job + suffix for suffix in ("-ref2.png", "-ref3.png", "-product.png") if job + suffix in names]


def matches(product: Path, source: Path) -> bool:
    if source.is_symlink() or product.is_symlink():
        raise ValueError("linked image")
    with Image.open(product) as a, Image.open(source) as b:
        return a.size == b.size and a.convert("RGBA").tobytes() == b.convert("RGBA").tobytes()


def audit(job: Path, inputs: Path) -> int:
    result = 0
    scenes = sorted(p for p in job.glob("scene*.png") if re.fullmatch(r"scene\d+\.png", p.name))
    if not scenes:
        print("No scene PNGs found")
        return 2
    for scene in scenes:
        names = []
        try:
            names = references(scene)
            same = matches(job / "product.png", inputs / names[0])
            status = "matches product.png" if same else "differs from product.png"
            result = max(result, int(not same))
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, Image.DecompressionBombError):
            status = "unverified"
            result = 2
        print(scene.name, *names, status)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path, help="original ad-work job folder")
    parser.add_argument("inputs", type=Path, help="ComfyUI input directory")
    args = parser.parse_args()
    raise SystemExit(audit(args.job.resolve(), args.inputs))
