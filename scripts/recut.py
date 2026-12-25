"""Make a short review cut from inspected takes. No generation.

python scripts/recut.py WORK NEW_DIR --hook 3 --shots 2 4 --frames 36 45 69 \
    --voice-end 2.78 --words 3 --title "Rose bear" --ffmpeg ffmpeg

WORK is the ad-work directory. Check that the first shot is a centred selfie
and the two cutaways are usable. Set the voice end in the pause after line 1.
The first caption contains --words words. The rest play over the reveal.
Replace --shots with --product-take FILE --frames 36 114 for one cutaway,
or --product-take FILE --frames 114 --voice-only 1.5 for no presenter
(1.5 is the caption change in seconds). Product audio is discarded.
"""
import argparse
import math
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import ads, gpu  # noqa: E402


def plan(frames, durations, voice_end, voice_only=None):
    if any(n <= 0 or n > math.floor(t * ads.FPS + 1e-4) for n, t in zip(frames, durations, strict=True)):
        raise ValueError("each shot needs enough original frames, without padding")
    lengths = [n / ads.FPS for n in frames]
    cut = lengths[0] if voice_only is None else voice_only
    if not 0 < cut < voice_end <= sum(lengths[:2]):
        raise ValueError("the hook must finish over the product reveal")
    if len(lengths) < 3 and sum(lengths) - voice_end < 0.75:
        raise ValueError("leave at least 0.75 seconds for the title")
    return lengths


def subtitles(hook, words, title, lengths, voice_end, voice_only=None):
    parts = hook.split()
    if not 0 < words < len(parts):
        raise ValueError("split the hook into two captions")
    cut = lengths[0] if voice_only is None else voice_only
    reveal = sum(lengths[:2]) if len(lengths) == 3 else voice_end
    end = sum(lengths)
    header = ads.captions([""], [(0, 0)], "", "", "", end).split("Dialogue:")[0]
    top = 375 if len(lengths) == 3 else 310
    events = [(0, cut, 1340 if voice_only is None else top, " ".join(parts[:words])),
              (cut, voice_end, top, " ".join(parts[words:])),
              (reveal, end, 1340 if len(lengths) == 3 else top, title)]
    for a, b, y, text in events:
        header += (f"Dialogue: 0,{ads._ts(a)},{ads._ts(b)},Hook,,0,0,0,,"
                   f"{{\\an5\\pos(510,{y})}}{ads._esc(text)}\n")
    return header


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--hook", type=int, default=1)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--shots", type=int, nargs=2)
    source.add_argument("--product-take", type=Path)
    parser.add_argument("--voice-only", type=float, metavar="CAPTION_SPLIT_SECONDS")
    parser.add_argument("--frames", type=int, nargs="+", required=True)
    parser.add_argument("--voice-end", type=float, required=True)
    parser.add_argument("--words", type=int, required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    w, out, k = args.work.resolve(), args.out.resolve(), args.hook
    ff = shutil.which(args.ffmpeg)
    if not ff:
        parser.error("ffmpeg is required")
    if args.voice_only is not None and not args.product_take:
        parser.error("--voice-only requires --product-take")
    clips = [args.product_take.resolve()] if args.product_take else [w / f"clip{i}.mp4" for i in args.shots]
    if args.voice_only is None:
        clips.insert(0, w / f"clip1-{k}.mp4")
    if len(args.frames) != len(clips):
        parser.error("supply one frame count per shot")
    durations = [ads._video_duration(ff, str(w), str(p)) for p in clips]
    lengths = plan(args.frames, durations, args.voice_end, args.voice_only)
    lines = (w / f"captions{k}.ass").read_text(encoding="utf8").splitlines()
    hook = next(x.split(",", 9)[9].split("}", 1)[-1] for x in lines if x.startswith("Dialogue:") and ",Hook," in x)
    subs = subtitles(hook, args.words, args.title, lengths, args.voice_end, args.voice_only)
    out.mkdir(parents=True, exist_ok=False)
    (out / "fonts").mkdir()
    if Path(ads.FONT).is_file():
        shutil.copy(ads.FONT, out / "fonts")
    (out / "captions.ass").write_text(subs, encoding="utf8")
    with gpu.model_turn():
        def run(*args):
            subprocess.run([ff, "-v", "error", "-n", *args], cwd=out, check=True)
        if args.product_take:
            run("-i", clips[-1], "-map", "0:v:0", "-c:v", "copy", *ads.AI_TAG, "product.mp4")
            clips[-1] = Path("product.mp4")
        run("-i", w / f"voice{k}.wav", "-af", f"atrim=end={args.voice_end},afade=t=out:"
            f"st={args.voice_end - 0.08}:d=0.08,apad=whole_dur={sum(lengths)}", "voice.wav")
        if args.voice_only is None:
            run("-i", clips[0], "-vf", "crop=trunc(ih*0.31875/2)*2:trunc(ih*0.56667/2)*2:(iw-ow)/2:ih*0.068",
                "-an", "-c:v", "libx264", "-crf", "14", *ads.AI_TAG, "face.mp4")
            clips[0] = Path("face.mp4")
        music = w / "music.flac"
        ads.assemble(ff, str(out), list(map(str, clips)), lengths, "review.mp4",
                     music=str(music) if music.is_file() else None, talks=[args.voice_only is None])
    print(out / "review.mp4")


if __name__ == "__main__":
    main()
