"""Score finished ads that have no review yet, so only ads that pass a quality bar are used.

    python scripts/review_new.py [--max 6] [--dir <home>/workspace/media]

A finished ad is a .mp4 with the media tools' .json beside it. Each gets one Astra review (astra_review.py,
about 20k tokens of your ChatGPT plan through the Codex CLI), recorded in <home>/reviews/. Stops early when the
usage limit is hit; the next run carries on. Schedule it (cron, Task Scheduler) to keep new ads scored.
"""
import argparse
import glob
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from harness.instructions import vaultone_home  # noqa: E402
from harness.reviews import best_score, cloud_off  # noqa: E402

REVIEW = os.path.join(ROOT, "harness", "builtin_skills", "ad-review", "scripts", "astra_review.py")


def todo(home: str, folder: str) -> list[str]:
    vids = [v for v in glob.glob(os.path.join(folder, "*.mp4")) if os.path.isfile(v[:-4] + ".json")]
    return sorted((v for v in vids if best_score(home, v) is None), key=os.path.getmtime, reverse=True)


def main() -> int:
    home = vaultone_home()
    a = argparse.ArgumentParser()
    a.add_argument("--max", type=int, default=6)
    a.add_argument("--dir", default=os.path.join(home, "workspace", "media"))
    args = a.parse_args()
    if cloud_off(home):
        print("Cloud reviews paused. Unscored videos stay in the queue.")
        return 0
    out = os.path.join(os.path.expanduser("~"), "vaultone-ab", "auto-reviews")
    os.makedirs(out, exist_ok=True)
    for v in todo(home, args.dir)[:args.max]:
        md = os.path.join(out, os.path.basename(v)[:-4] + ".md")
        r = subprocess.run([sys.executable, REVIEW, v, md], capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        print(f"{best_score(home, v)}\t{os.path.basename(v)}\trc {r.returncode}", flush=True)
        if r.returncode and "limit" in (r.stdout + r.stderr).lower():
            print("Astra's usage limit: the next run carries on")
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
