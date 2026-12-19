"""Review selected ad cutaways against plain and trained Z-Image stills, without changing the ad."""
import argparse
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import ads, media, prompting, train, workflows  # noqa: E402
from harness.gpu import model_turn  # noqa: E402
from harness.hardlines import check  # noqa: E402
from harness.instructions import vaultone_home  # noqa: E402


def plan(ad: Path, shots: list[int], product: str, seed: int) -> dict:
    meta = json.loads(ad.read_text(encoding="utf-8"))
    look = meta.get("look", "ugc")
    scenes = meta.get("scenes")
    stem = re.sub(r"-ad(?:-hook\d+)?$", "", ad.stem)
    if (meta.get("tool") != "make_ad" or not isinstance(scenes, list) or not scenes
            or not all(isinstance(s, str) for s in scenes) or stem == ad.stem or look not in prompting.CANDID):
        raise ValueError("supply a make_ad sidecar with a realistic photo style")
    if not shots or len(set(shots)) != len(shots) or not all(1 <= i <= len(scenes) for i in shots):
        raise ValueError(f"choose distinct shot numbers between 1 and {len(scenes)}")
    if not 0 <= seed <= 2**64 - max(shots):
        raise ValueError("each shot seed must fit an unsigned 64-bit integer")
    work = ad.parent / "ad-work" / stem
    rows = {}
    for i in shots:
        # make_ad saves the resolved camera movement after the direction, including for hook variants.
        scene, _, move = scenes[i - 1].rpartition("  [")
        key = next((k for k, v in ads.CAMERAS.items() if move == v + "]"), None)
        if not key or key == "talk":
            raise ValueError(f"shot {i} needs a known cutaway camera")
        frame, _, show = ads.parts(scene)
        prompt = product + ", " + prompting.candid(look, key, frame, show, "", False)
        check(prompt)
        original = work / f"scene{i}.png"
        if not original.is_file():
            raise ValueError(f"missing reference still {original}")
        rows[i] = {"reference": str(original), "prompt": prompt, "seed": seed + i - 1}
    return rows


def compare(cfg: dict, ad: Path, shots: list[int], product: str, seed: int, out: Path) -> None:
    name = train.name_of(product)
    if not product.strip() or name not in train.trained(cfg["comfy_dir"]):
        raise ValueError(f"no trained product '{name}'")
    rows = plan(ad, shots, name, seed)
    out.mkdir(parents=True, exist_ok=False)
    (out / "plan.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    sheet = Image.new("RGB", (3 * 256, len(rows) * 472), "white")
    draw = ImageDraw.Draw(sheet)
    with model_turn(on_wait=lambda: print("waiting for the GPU", flush=True)):
        media.unload_llms()
        c = media.Comfy(cfg)
        c.start()
        try:
            for row, (i, item) in enumerate(rows.items()):
                for col, arm in enumerate(("reference", "plain", "trained")):
                    path = Path(item["reference"])
                    if arm != "reference":
                        graph = workflows.image(cfg, item["prompt"], width=768, height=1344,
                                                lora=train.lora_file(name) if arm == "trained" else "")
                        graph["run"]["inputs"]["seed"] = item["seed"]
                        path = out / f"scene{i}-{arm}.png"
                        path.write_bytes(c.fetch(c.run(graph)[0]))
                    x, y = col * 256, row * 472
                    draw.text((x + 6, y + 4), f"Shot {i} / {arm}", fill="black")
                    with Image.open(path) as im:
                        im.thumbnail((256, 448))
                        sheet.paste(im, (x + (256 - im.width) // 2, y + 24))
        finally:
            c.stop()
    sheet.save(out / "comparison.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ad", type=Path, help="existing make_ad JSON file")
    parser.add_argument("out", type=Path, help="new review directory")
    parser.add_argument("product", help="trained product name")
    parser.add_argument("--shots", type=int, nargs="+", required=True, help="one-based product cutaways")
    parser.add_argument("--seed", type=int, default=42, help="seed for shot 1, incremented by shot number")
    args = parser.parse_args()
    cfg = media.config(vaultone_home())
    if not cfg:
        parser.error("configure local ComfyUI first")
    try:
        compare(cfg, args.ad.resolve(), args.shots, args.product, args.seed, args.out)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(args.out / "comparison.png")


if __name__ == "__main__":
    main()
