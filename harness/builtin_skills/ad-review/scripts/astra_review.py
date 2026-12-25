"""Second opinion on a finished ad from GPT-6.3 Astra through your Codex login (codex exec).

    python astra_review.py VIDEO.mp4 [OUT.md] [--fps 3] [--no-record]

Sends every frame at --fps (360 px wide, in order) and asks for each AI tell with its frame numbers and a 1-10
realism score. On a calibration ad with a fused hand, a changed animal and 12 of 18 s frozen it scored 2/10 and
named every flaw a person had found. About 20k tokens an ad from your ChatGPT plan allowance: use it on finished
ads, not on every take."""
import glob
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from harness import reviews  # noqa: E402
from harness.instructions import vaultone_home  # noqa: E402
from harness.paths import find_ffmpeg  # noqa: E402

ASK = ("These are all the frames of a vertical TikTok product ad, {fps} frames per second, in order. Judge it as "
       "a viewer scrolling TikTok would. List every moment that gives away that it is AI-made or not real footage: "
       "shapes that morph, limbs or hands that are wrong or fused, objects floating or melting, the product "
       "changing, faces changing, places or people changing between shots, and shots that are frozen like a photo "
       "(no movement for a second or more), with the frame numbers. Then say in one line whether a real buyer "
       "would believe this was filmed on a phone, and give a 1-10 realism score.")


def _record(video: str, text: str, frames_dir: str, fps: float) -> None:
    """Keep the review, with the frames its numbers refer to, in the home's reviews/ (the judge's training set)."""
    row = reviews.record(vaultone_home(), video, "astra", text, frames_dir=frames_dir, fps=fps, source="astra_review.py")
    print(f"[kept as review data: reviews/{row['ad']}.jsonl, score {row['score']}, {len(row['tells'])} tells]",
          file=sys.stderr)


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    fps = float(sys.argv[sys.argv.index("--fps") + 1]) if "--fps" in sys.argv else 3.0
    if not args:
        print(__doc__)
        return 2
    if reviews.cloud_off(vaultone_home()):
        print("Cloud reviews paused. No verdict issued.", file=sys.stderr)
        return 1
    video, out = args[0], (args[1] if len(args) > 1 and not args[1].replace(".", "").isdigit() else None)
    ffmpeg = find_ffmpeg() or "ffmpeg"
    codex = shutil.which("codex") or shutil.which("codex.cmd")
    if not codex:
        print("codex is not installed (npm install -g @openai/codex, then codex login)")
        return 1
    with tempfile.TemporaryDirectory() as d:
        subprocess.run([ffmpeg, "-v", "error", "-y", "-i", video, "-vf", f"fps={fps:g},scale=360:-2",
                        os.path.join(d, "f%03d.jpg")], check=True)
        frames = sorted(glob.glob(os.path.join(d, "f*.jpg")))
        if not frames or reviews.cloud_off(vaultone_home()):
            print("No frames or cloud reviews paused. No verdict issued.", file=sys.stderr)
            return 1
        cmd = [codex, "exec", "--skip-git-repo-check", "-s", "read-only", "-m", "gpt-6.3-astra"]
        for f in frames:
            cmd += ["-i", f]
        p = subprocess.run(cmd + ["--", ASK.format(fps=f"{fps:g}")], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=900)
        text = p.stdout.split("\ncodex\n", 1)[-1].split("\ntokens used", 1)[0].strip()
        if p.returncode or not text:
            reason = "usage limit" if "limit" in (p.stdout + p.stderr).lower() else "no verdict"
            print(f"Review failed ({reason}).", file=sys.stderr)
            return p.returncode or 1
        if "--no-record" not in sys.argv:
            _record(video, text, d, fps)
    if out:
        Path(out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return p.returncode


if __name__ == "__main__":
    sys.exit(main())
