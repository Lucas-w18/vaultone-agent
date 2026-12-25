"""Motion per clip: mean optical-flow magnitude (px/frame at 270 px wide), split into
whole-frame drift (camera) and what moves against it (subject)."""
import subprocess
import sys
from itertools import pairwise
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from harness.paths import find_ffmpeg  # noqa: E402

FF = find_ffmpeg() or "ffmpeg"

def frames(path, seconds=None):
    cmd = [FF, "-v", "error", "-i", path] + (["-t", str(seconds)] if seconds else []) + [
        "-vf", "fps=12,scale=270:-2,format=gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    w = 270
    h = len(raw) // w
    # find height from the probe
    p = subprocess.run([FF[::-1].replace("gepmff", "eborpff", 1)[::-1], "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height", "-of", "csv=p=0", path], capture_output=True, text=True)
    W, H = map(int, p.stdout.strip().split(",")[:2])
    h = int(round(H * 270 / W / 2) * 2)
    return np.frombuffer(raw, np.uint8)[: len(raw) // (w * h) * w * h].reshape(-1, h, w)

def motion(path, seconds=None):
    f = frames(path, seconds)
    cam, subj = [], []
    for a, b in pairwise(f):
        fl = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
        med = np.median(fl.reshape(-1, 2), axis=0)
        cam.append(np.linalg.norm(med))
        subj.append(np.percentile(np.linalg.norm(fl - med, axis=2), 90))
    return float(np.mean(cam)), float(np.mean(subj))

if __name__ == "__main__":
    for p in sys.argv[1:]:
        c, s = motion(p)
        print(f"cam {c:5.2f}  subj90 {s:5.2f}  {p.split('/')[-2][16:30]}/{p.split('/')[-1]}")
