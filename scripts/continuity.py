"""Compare a cast cutout with a fixed portrait or a separate room reference, stills only."""
import argparse
import json
import sys
import uuid
from pathlib import Path

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import ads, gpu, media, prompting, workflows  # noqa: E402
from harness.hardlines import check  # noqa: E402
from harness.instructions import vaultone_home  # noqa: E402


def plan(meta, product, seed):
    if not isinstance(meta, dict):
        raise ValueError("expected a make_ad sidecar")
    scenes = meta.get("scenes")
    look = meta.get("look", "ugc")
    if (meta.get("tool") != "make_ad" or not isinstance(look, str) or look not in prompting.CANDID or not isinstance(scenes, list)
            or not 1 <= len(scenes) <= ads.MAX_SHOTS or not all(isinstance(s, str) for s in scenes)):
        raise ValueError("expected a candid make_ad sidecar")
    if not 0 <= seed <= 2**64 - len(scenes):
        raise ValueError("shot seeds must fit unsigned 64-bit integers")
    rows = []
    for index, scene in enumerate(scenes):
        direction, sep, move = scene.rpartition("  [")
        key = next((k for k, v in ads.CAMERAS.items() if move == v + "]"), None)
        if not sep or not key:
            raise ValueError(f"unknown camera in shot {index + 1}")
        frame, _, show = ads.parts(direction)
        prompt = prompting.candid(look, key, frame, show, product, key == "talk")
        use_cast = key not in ("macro", "pov")
        if use_cast:
            prompt += ads.SAME_PHOTO
        check(prompt)
        rows.append(dict(prompt=prompt, seed=seed + index, cutout=use_cast))
    return rows


def compare(cfg, rows, product, cast, location, out, *, interiors=None):
    if interiors is not None:
        if not interiors or any(n < 1 or n > len(rows) for n in interiors):
            raise ValueError("interiors must be one-based shot numbers in this ad")
        rows = [dict(row, add_room=n in interiors) for n, row in enumerate(rows, 1)]
    if not cfg:
        raise ValueError("configure local ComfyUI first")
    if not ads.ideogram_ok(cfg):
        raise ValueError("Ideogram must be enabled for this review")
    inputs = [media.as_png(path.read_bytes()) for path in (product, cast, location)]
    out.mkdir(parents=True, exist_ok=False)
    (out / "plan.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    sheet = Image.new("RGB", (256 * len(rows), 896), "white")
    with gpu.model_turn():
        c = media.Comfy(cfg)
        if not c.up():
            raise ValueError("requires a running local ComfyUI")
        prefix = uuid.uuid4().hex
        item, person, place = [c.upload(data, f"{prefix}-{i}.png") for i, data in enumerate(inputs)]
        for i, row in enumerate(rows):
            for j, arm in enumerate(("cutout", "location")):
                refs = [person] if row["cutout"] else []
                path = out / f"{arm}{i + 1}.png"
                if arm == "location" and interiors is not None and not row["add_room"]:
                    # Keep every unselected shot pixel-identical.
                    path.write_bytes((out / f"cutout{i + 1}.png").read_bytes())
                else:
                    if arm == "location":
                        refs = [place] if interiors is None else [*refs, place]
                    graph = workflows.ideogram_scene(cfg, item, row["prompt"], extra=refs, magic=False)
                    graph["noise"]["inputs"]["noise_seed"] = row["seed"]
                    path.write_bytes(c.fetch(c.run(graph)[0]))
                with Image.open(path) as im:
                    sheet.paste(ImageOps.pad(im, (256, 448)), (256 * i, 448 * j))
    sheet.save(out / "comparison.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ad", type=Path, help="make_ad JSON sidecar")
    parser.add_argument("product", type=Path, help="fixed product photo")
    parser.add_argument("cast", type=Path, help="presenter cutout")
    parser.add_argument("location", type=Path, help="intact portrait, or empty room with --interiors")
    parser.add_argument("out", type=Path, help="new review directory")
    parser.add_argument("--description", default="", help="short product description for both arms")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--interiors", type=int, nargs="+", help="add the empty room only on these shots (one-based)")
    args = parser.parse_args()
    try:
        rows = plan(json.loads(args.ad.read_text(encoding="utf-8")), args.description, args.seed)
        compare(media.config(vaultone_home()), rows, args.product, args.cast, args.location, args.out,
                interiors=args.interiors)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(args.out / "comparison.png")


if __name__ == "__main__":
    main()
