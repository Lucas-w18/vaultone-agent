"""How well a talking face's lips match a voice: SyncNet (Chung & Zisserman,
"Out of time", 2016; MIT), the same score lip-sync papers report as LSE-C/LSE-D.

Run with the SyncNet environment's Python (see docs/SETUP-MEDIA.md):
    python syncscore.py <syncnet_python folder> <video> [voice.wav]
Prints JSON: {"offset": frames the voice is late (+) or early (-) at 25 fps,
"conf": confidence (real footage ~6-9; under ~3 the lips don't follow the
voice), "dist": distance at the best offset, "frames": n, "face": share of frames with a face}. Without a wav the
video's own sound is used.

It follows the reference pipeline (run_pipeline.py + SyncNetInstance.evaluate)
step for step: 25 fps, S3FD face boxes median-smoothed over 13 frames, the
same 224x224 crop with 40% margin, MFCCs of 16 kHz audio, +-15 frame search.
It runs on the CPU, so it can score while the GPU renders.
"""
import json
import os
import subprocess
import sys

import numpy as np


def _frames(ffmpeg, video):
    probe = subprocess.run([ffmpeg, "-i", video], capture_output=True, text=True, errors="replace", timeout=60).stderr
    import re
    w, h = map(int, re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", probe).groups())
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", video, "-vf", "fps=25", "-f", "rawvideo", "-pix_fmt", "bgr24",
                          "-"], capture_output=True, check=True, timeout=600).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)


def _audio(ffmpeg, src):
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", src, "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                         capture_output=True, check=True, timeout=600).stdout
    return np.frombuffer(raw, np.int16)


def portrait_faces(src):
    """Read one PNG on stdin using the same detector as the sync check."""
    sys.path.insert(0, src)
    os.chdir(src)
    import cv2
    from detectors import S3FD
    frame = cv2.imdecode(np.frombuffer(sys.stdin.buffer.read(), np.uint8), cv2.IMREAD_COLOR)
    boxes = S3FD(device="cpu").detect_faces(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB),
                                           conf_th=0.9, scales=[0.5])
    return {"faces": [list(map(int, b[:4])) for b in boxes]}


def score(src, video, wav=None, ffmpeg="ffmpeg"):
    video, wav = os.path.abspath(video), wav and os.path.abspath(wav)
    sys.path.insert(0, src)
    os.chdir(src)                                      # S3FD loads its weights from a relative path
    import cv2
    import python_speech_features
    import torch
    from detectors import S3FD
    from scipy import signal
    from SyncNetInstance import SyncNetInstance, calc_pdist

    frames = _frames(ffmpeg, video)
    audio = _audio(ffmpeg, wav or video)
    det = S3FD(device="cpu")
    boxes, last, seen = [], None, 0
    for f in frames:                                   # the most confident face; hold the last one through a miss
        b = det.detect_faces(cv2.cvtColor(f, cv2.COLOR_BGR2RGB), conf_th=0.9, scales=[0.25])
        if len(b):
            last, seen = b[np.argmax(b[:, 4])][:4], seen + 1
        boxes.append(last)
    in_view = round(seen / max(len(frames), 1), 3)
    if last is None:
        return {"offset": 0, "conf": 0.0, "dist": None, "frames": len(frames), "face": 0.0, "error": "no face found"}
    first = next(b for b in boxes if b is not None)
    boxes = np.array([b if b is not None else first for b in boxes])
    k = min(13, len(boxes) // 2 * 2 - 1) if len(boxes) > 2 else 1
    s = signal.medfilt(np.maximum(boxes[:, 3] - boxes[:, 1], boxes[:, 2] - boxes[:, 0]) / 2, k)
    y = signal.medfilt((boxes[:, 1] + boxes[:, 3]) / 2, k)
    x = signal.medfilt((boxes[:, 0] + boxes[:, 2]) / 2, k)
    cs, crops = 0.4, []
    for i, f in enumerate(frames):
        bs = s[i]
        bsi = int(bs * (1 + 2 * cs))
        p = np.pad(f, ((bsi, bsi), (bsi, bsi), (0, 0)), "constant", constant_values=(110, 110))
        my, mx = y[i] + bsi, x[i] + bsi
        face = p[int(my - bs):int(my + bs * (1 + 2 * cs)), int(mx - bs * (1 + cs)):int(mx + bs * (1 + cs))]
        crops.append(cv2.resize(face, (224, 224)))

    net = SyncNetInstance(device="cpu")
    net.loadParameters(os.path.join(src, "data", "syncnet_v2.model"))
    net.__S__.eval()
    im = torch.from_numpy(np.transpose(np.stack(crops, 3)[None], (0, 3, 4, 1, 2)).astype(float)).float()
    mfcc = np.stack([np.array(c) for c in zip(*python_speech_features.mfcc(audio, 16000))])
    cc = torch.from_numpy(mfcc[None, None].astype(float)).float()
    last_frame = min(len(crops), len(audio) // 640) - 5
    if last_frame < 10:
        return {"offset": 0, "conf": 0.0, "dist": None, "frames": len(frames), "face": in_view, "error": "too short"}
    with torch.no_grad():
        imf = torch.cat([net.__S__.forward_lip(torch.cat([im[:, :, v:v + 5] for v in range(i, min(last_frame, i + 20))]))
                         for i in range(0, last_frame, 20)])
        ccf = torch.cat([net.__S__.forward_aud(torch.cat([cc[:, :, :, v * 4:v * 4 + 20]
                                                          for v in range(i, min(last_frame, i + 20))]))
                         for i in range(0, last_frame, 20)])
    mdist = torch.mean(torch.stack(calc_pdist(imf, ccf, vshift=15), 1), 1)
    minval, minidx = torch.min(mdist, 0)
    return {"offset": int(15 - minidx), "conf": round(float(torch.median(mdist) - minval), 3),
            "dist": round(float(minval), 3), "frames": len(frames), "face": in_view}


if __name__ == "__main__":
    a = sys.argv[1:]
    result = portrait_faces(a[0]) if a[1] == "--portrait" else score(
        a[0], a[1], a[2] if len(a) > 2 else None, os.environ.get("FFMPEG", "ffmpeg"))
    print(json.dumps(result))
