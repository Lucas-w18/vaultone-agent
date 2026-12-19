"""Compare product LoRA checkpoints in a fresh directory without installing any of them."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import media, train  # noqa: E402
from harness.gpu import model_turn  # noqa: E402
from harness.instructions import vaultone_home  # noqa: E402


def dataset(work: Path, photos: Path, name: str, subject: str | None, captions: Path | None) -> str:
    files = sorted(p for p in photos.iterdir() if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"})
    if not 4 <= len(files) <= 30:
        raise ValueError("supply 4-30 photos in one directory")
    texts = []
    if captions is not None:
        prefix = train.name_of(name) + ", "
        if len({p.stem.casefold() for p in files}) != len(files):
            raise ValueError("each photo needs a unique stem for its caption")
        for photo in files:
            path = captions / (photo.stem + ".txt")
            text = path.read_text(encoding="utf-8").strip()
            if not text.startswith(prefix) or len(text.splitlines()) != 1:
                raise ValueError(f"{path} needs one caption starting with {prefix!r}")
            texts.append(text)
    work.mkdir(parents=True, exist_ok=False)
    toml = train.prepare(str(work), [p.read_bytes() for p in files], name, subject or "")
    for k, photo in enumerate(files):
        target = work / "images" / f"{k:02d}.txt"
        if not target.exists():
            raise ValueError(f"unusable photo: {photo}")
        if texts:
            target.write_text(texts[k], encoding="utf-8")
    return toml


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new directory for images, cache, log and converted checkpoints")
    parser.add_argument("photos", type=Path)
    parser.add_argument("name", help="product trigger word")
    caption = parser.add_mutually_exclusive_group(required=True)
    caption.add_argument("--subject", help="one description shared by all photos")
    caption.add_argument("--captions", type=Path, help="directory of matching .txt files with the trigger word")
    parser.add_argument("--steps", type=int, choices=[300, 400], default=300)
    args = parser.parse_args()
    cfg = media.config(vaultone_home())
    if not cfg:
        parser.error("configure local ComfyUI first")
    comfy = cfg["comfy_dir"]
    missing = train.ready(comfy)
    if missing:
        parser.error(missing)
    work = args.out.resolve()
    try:
        toml = dataset(work, args.photos, args.name, args.subject, args.captions)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    cmds = train.commands(str(work), toml, comfy, args.steps, save_every=100)
    with model_turn(on_wait=lambda: print("waiting for the GPU", flush=True)):
        media.unload_llms()
        train.run_commands(str(work), cmds, log=lambda msg: print(msg, flush=True))
    print(f"Checkpoints saved in {work}. No product installed.")


if __name__ == "__main__":
    main()
