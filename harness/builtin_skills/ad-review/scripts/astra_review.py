"""Second opinion on a finished ad from GPT-6.3 Astra through your Codex login (codex exec).

    python astra_review.py VIDEO.mp4 [OUT.md] [--fps 3] [--no-record] [--local]

Sends every frame at --fps (360 px wide, in order) and the moments something pops up large, and asks for four marks: does it look
filmed, would somebody watch it, is the edit whole, is the product right. The lowest is the score. (Until 12-27 it only counted AI tells:
clips in which nothing happens got 8, the stories the owner liked got 4 to 6.) About 20k tokens an ad from your ChatGPT plan allowance: use it on finished
ads, not on every take."""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from harness import reviews  # noqa: E402
from harness.instructions import vaultone_home  # noqa: E402
from harness.paths import find_ffmpeg  # noqa: E402

PARTS = ("real", "watch", "edit", "product")
ASK = """You decide whether a short vertical video goes out on a channel people follow for its little stories. The first {n} pictures are the whole video, {fps} frames per second, in order. {close}
{said}
Somebody scrolls past on a phone. Judge what they notice, in four separate marks from 1 to 10. Do not let one mark pull another.
1. real: does the filmed part look filmed? Faults: a face that changes or melts, plastic or smeared skin, wrong or fused hands, things or people that change size, shape or place between shots, floating, no movement at all in somebody who should be alive.
   NOT faults, because every edited video has them: captions, big words, stickers, a full-screen card or a frozen moment under it, punch-ins, a music-video light, a real camera instead of a phone.
2. watch: would they stay? Within a second there is a person, a situation and an open question; every shot adds something; without sound one understands it; the end pays off. A product in front of a camera with words on it is not a story: at most 4, however clean it looks.
3. edit: every word whole and readable, each sticker or card whole, sharp, beautiful and at the right moment, and belonging to exactly this story. A broken, generic or puzzling one: at most 5. No edit at all: judge the cuts and leave the rest.
4. product: the thing somebody can buy looks the same in every shot, in shape and in size beside people, and the story would fall apart without it.
What the marks mean: 9 as good as the best channels; 7 somebody scrolling notices nothing wrong; 5 many notice something; 3 everybody does.
First a table of the faults: | Frames | What is wrong, exactly | Severity (critical, major, moderate, minor) |. Only what somebody can really see; do not fill it up. Then one sentence: the one change that would help most. Then one line of JSON, nothing after it:
{{"real": 0, "watch": 0, "edit": 0, "product": 0}}"""


def marks(text: str) -> dict:
    """The four marks out of the answer, {} when one is missing: half a verdict is none."""
    for found in reversed(re.findall(r"\{[^{}]*\}", text or "")):
        try:
            d = json.loads(found)
            if all(1 <= float(d[k]) <= 10 for k in PARTS):
                return {k: float(d[k]) for k in PARTS}
        except (ValueError, KeyError, TypeError):
            continue
    return {}


def about(video: str) -> tuple[str, list[float]]:
    """What the narrator says and the moments something pops up, out of the .json beside the video."""
    try:
        with open(os.path.splitext(video)[0] + ".json", encoding="utf-8") as f:
            d = json.load(f)
        return str(d.get("said") or ""), [float(x) for x in d.get("moments") or []][:8]
    except (OSError, ValueError, TypeError):
        return "", []


def by_local(ask: str, frames: list[str], close: list[str]) -> str:
    """The same question to the model on this PC. Six frames on one sheet: fifty single pictures do not fit into its memory."""
    import io

    from PIL import Image

    from harness import gpu, media, qa
    sheets = []
    for k in range(0, len(frames), 6):
        ims = [Image.open(f).convert("RGB") for f in frames[k:k + 6]]
        page = Image.new("RGB", (sum(i.width for i in ims) + 8 * len(ims), ims[0].height), "white")
        for i, im in enumerate(ims):
            page.paste(im, (i * (im.width + 8), 0))
        b = io.BytesIO()
        page.save(b, "JPEG", quality=90)
        sheets.append(b.getvalue())
    ask = f"The video comes as {len(sheets)} sheets, each with six frames in order from left to right: sheet 1 has frames 1 to 6, sheet 2 has 7 to 12, and so on.\n" + ask
    with gpu.model_turn(vaultone_home(), timeout=6 * 3600, soon=True, who="Review", doing="The local model reviews a finished video"):
        try:
            return media.see(qa.VLM, ask, [*sheets, *(Path(f).read_bytes() for f in close)], side=1536, max_tokens=6000, temperature=.2)
        finally:
            media.unload_llms()


def _record(video: str, text: str, frames_dir: str, fps: float, kind: str = "astra") -> None:
    """Keep the review, with the frames its numbers refer to, in the home's reviews/ (the judge's training set)."""
    row = reviews.record(vaultone_home(), video, kind, text, frames_dir=frames_dir, fps=fps, source="astra_review.py")
    print(f"[kept as review data: reviews/{row['ad']}.jsonl, score {row['score']}, {len(row['tells'])} tells]",
          file=sys.stderr)


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    fps = float(sys.argv[sys.argv.index("--fps") + 1]) if "--fps" in sys.argv else 3.0
    if not args:
        print(__doc__)
        return 2
    local = "--local" in sys.argv
    if not local and reviews.cloud_off(vaultone_home()):
        print("Cloud reviews paused. No verdict issued.", file=sys.stderr)
        return 1
    video, out = args[0], (args[1] if len(args) > 1 and not args[1].replace(".", "").isdigit() else None)
    ffmpeg = find_ffmpeg() or "ffmpeg"
    codex = shutil.which("codex") or shutil.which("codex.cmd")
    if not codex and not local:
        print("codex is not installed (npm install -g @openai/codex, then codex login)")
        return 1
    with tempfile.TemporaryDirectory() as d:
        subprocess.run([ffmpeg, "-v", "error", "-y", "-i", video, "-vf", f"fps={fps:g},scale=360:-2",
                        os.path.join(d, "f%03d.jpg")], check=True)
        frames = sorted(glob.glob(os.path.join(d, "f*.jpg")))
        if not frames or (not local and reviews.cloud_off(vaultone_home())):
            print("No frames or cloud reviews paused. No verdict issued.", file=sys.stderr)
            return 1
        cmd = [codex, "exec", "--skip-git-repo-check", "-s", "read-only", "-m", "gpt-6.3-astra"]
        said, moments = about(video)
        close = []
        for k, at in enumerate(moments):
            close.append(os.path.join(d, f"close{k + 1}.jpg"))
            subprocess.run([ffmpeg, "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", video, "-frames:v", "1", "-vf", "scale=810:-2", close[-1]], check=True)
        for f in [*frames, *close]:
            cmd += ["-i", f]
        ask = ASK.format(n=len(frames), fps=f"{fps:g}", said=f'The narrator says: "{said}"' if said else "",
                         close=f"The last {len(close)} pictures show, larger, the moments something pops up in the edit." if close else "")
        if local:
            p = subprocess.CompletedProcess([], 0, by_local(ask, frames, close), "")
        else:                                            # the question goes in by stdin: codex.cmd cuts an argument at its first line break
            p = subprocess.run([*cmd, "-"], input=ask, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
        text = p.stdout.split("\ncodex\n", 1)[-1].split("\ntokens used", 1)[0].strip()
        if p.returncode or not text:
            reason = "usage limit" if "limit" in (p.stdout + p.stderr).lower() else "no verdict"
            print(f"Review failed ({reason}).", file=sys.stderr)
            return p.returncode or 1
        if not (got := marks(text)):
            print("Review failed (no marks). It said: " + text[-300:], file=sys.stderr)
            return 1
        text += f"\n\nWeakest: {min(got, key=got.get)}. Score: {min(got.values()):g}/10"
        if "--no-record" not in sys.argv:
            _record(video, text, d, fps, "local" if local else "astra")
    if out:
        Path(out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return p.returncode


if __name__ == "__main__":
    sys.exit(main())
