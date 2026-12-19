"""Second opinion on a finished ad from GPT-6.3 Astra through the owner's Codex login (codex exec).

    python astra_review.py VIDEO.mp4 [OUT.md] [--fps 3] [--no-record]

Sends every frame at --fps (360 px wide, in order) and asks for each AI tell with its frame numbers and a 1-10
realism score. Calibrated 2026-12-14: the live paw balm ad (a fused paw-hand, a changed dog, 12 of 18 s frozen)
scored 2/10 with every flaw the owner saw; the best A/B ad so far (round 11 raincoat) had no frozen shot and was
faulted on a repeated presenter take, the coat changing design and the house changing. About 20k tokens an ad,
out of the owner's ChatGPT plan allowance: use it on finished A/B ads, not on every take."""
import glob
import os
import shutil
import subprocess
import sys
import tempfile

ASK = ("These are all the frames of a vertical TikTok product ad, {fps} frames per second, in order. Judge it as "
       "a viewer scrolling TikTok would. List every moment that gives away that it is AI-made or not real footage: "
       "shapes that morph, limbs or hands that are wrong or fused, objects floating or melting, the product "
       "changing, faces changing, places or people changing between shots, and shots that are frozen like a photo "
       "(no movement for a second or more), with the frame numbers. Then say in one line whether a real buyer "
       "would believe this was filmed on a phone, and give a 1-10 realism score.")


def _record(video: str, text: str, frames_dir: str, fps: float) -> None:
    """Keep the review, with the frames its numbers refer to, in the home's reviews/ (the judge's training set)."""
    try:
        from harness import reviews
        from harness.instructions import vaultone_home
    except ImportError:
        return
    row = reviews.record(vaultone_home(), video, "astra", text, frames_dir=frames_dir, fps=fps, source="astra_review.py")
    print(f"[kept as review data: reviews/{row['ad']}.jsonl, score {row['score']}, {len(row['tells'])} tells]",
          file=sys.stderr)


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    fps = float(sys.argv[sys.argv.index("--fps") + 1]) if "--fps" in sys.argv else 3.0
    if not args:
        print(__doc__)
        return 2
    video, out = args[0], (args[1] if len(args) > 1 and not args[1].replace(".", "").isdigit() else None)
    ffmpeg = shutil.which("ffmpeg") or (shutil.which("ffmpeg") or next(iter(glob.glob(os.path.join(os.environ.get("VAULTONE_AI_DIR", "C:/ai"), "ffmpeg", "*", "bin", "ffmpeg*"))), "ffmpeg"))
    codex = shutil.which("codex") or shutil.which("codex.cmd")
    if not codex:
        print("codex is not installed (npm install -g @openai/codex, then codex login)")
        return 1
    with tempfile.TemporaryDirectory() as d:
        subprocess.run([ffmpeg, "-v", "error", "-y", "-i", video, "-vf", f"fps={fps:g},scale=360:-2",
                        os.path.join(d, "f%03d.jpg")], check=True)
        frames = sorted(glob.glob(os.path.join(d, "f*.jpg")))
        cmd = [codex, "exec", "--skip-git-repo-check", "-s", "read-only", "-m", "gpt-6.3-astra"]
        for f in frames:
            cmd += ["-i", f]
        p = subprocess.run(cmd + ["--", ASK.format(fps=f"{fps:g}")], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=900)
        text = p.stdout.split("\ncodex\n", 1)[-1].split("\ntokens used", 1)[0].strip() or p.stderr[-800:]
        if p.returncode == 0 and "--no-record" not in sys.argv:
            _record(video, text, d, fps)
    if out:
        open(out, "w", encoding="utf-8").write(text + "\n")
    print(text)
    return p.returncode


if __name__ == "__main__":
    sys.exit(main())
