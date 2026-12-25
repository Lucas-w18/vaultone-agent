"""Render every photo option of harness/director.py, to see that it works and to make the buttons' pictures.

    python scripts/director_sheet.py product.png OUT_DIR --what "a green ceramic mug" [--engine qwen]

Writes OUT_DIR/<engine>-<group>-<option>.png and a contact sheet per engine.
"""
import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import director, media, workflows  # noqa: E402
from harness.gpu import model_turn  # noqa: E402
from harness.instructions import vaultone_home  # noqa: E402


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("product", type=Path)
    a.add_argument("out", type=Path)
    a.add_argument("--what", required=True, help="the product in a few words")
    a.add_argument("--where", default="on a wooden table at home")
    a.add_argument("--engine", choices=("ideogram", "qwen"), action="append")
    a.add_argument("--only", action="append", metavar="GROUP:OPTION", help="render just this one, e.g. light:studio")
    args = a.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    cfg = media.config(vaultone_home())
    if cfg is None:
        print("ComfyUI is not installed")
        return 1
    shots = [(g, n) for g, names in director.PHOTO.items() for n in names
             if not args.only or f"{g}:{n}" in args.only]
    with model_turn(timeout=6 * 3600):
        media.unload_llms()
        c = media.Comfy(cfg)
        c.start()
        photo = c.upload(media.as_png(args.product.read_bytes()), "director.png")
        for engine in args.engine or ("ideogram", "qwen"):
            wide = max(len(names) for names in director.PHOTO.values())
            sheet = Image.new("RGB", (wide * 240, len(director.PHOTO) * 440), "white")
            for group, name in shots:
                prompt = director.direct("photo", f"A photo of {args.what} from image 1 {args.where}", {group: name})
                graph = (workflows.ideogram_scene(cfg, photo, prompt, width=720, height=1280, magic=False)
                         if engine == "ideogram" else workflows.scene(cfg, photo, prompt, width=720, height=1280))
                path = args.out / f"{engine}-{group}-{name.replace(' ', '-')}.png"
                path.write_bytes(c.fetch(c.run(graph)[0]))
                row, col = list(director.PHOTO).index(group), list(director.PHOTO[group]).index(name)
                with Image.open(path) as im:
                    sheet.paste(im.convert("RGB").resize((236, 420)), (col * 240, row * 440 + 18))
                ImageDraw.Draw(sheet).text((col * 240 + 4, row * 440 + 3), f"{group}: {name}", fill="black")
                print(path.name, flush=True)
            sheet.save(args.out / f"{engine}{'-only' if args.only else ''}.jpg", quality=88)
        c.free()
    return 0


if __name__ == "__main__":
    sys.exit(main())
