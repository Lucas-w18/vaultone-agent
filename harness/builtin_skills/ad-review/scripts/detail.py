"""Inspect a detail on one uncut take using OpenCV in the motion-meter environment.

python detail.py VIDEO X Y WIDTH HEIGHT
Select a first-frame rectangle on a 360 x 640 preview of a vertical clip.
A low score can also mean a viewpoint change. Use it to find frames to inspect.
"""

import argparse
import json

import cv2 as cv
import numpy as np


def monitor(path, rect):
    x, y, w, h = rect
    if min(x, y) < 0 or min(w, h) < 12 or x + w > 360 or y + h > 640:
        raise ValueError("use an in-frame rectangle at least 12 pixels each way")
    cap = cv.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError("cannot open clip")
    try:
        return _track(cap, rect)
    finally:
        cap.release()


def _track(cap, rect):
    total = int(cap.get(cv.CAP_PROP_FRAME_COUNT))
    tracks = []
    prev = None
    while True:
        ok, raw = cap.read()
        if not ok:
            break
        f = cv.resize(cv.cvtColor(raw, cv.COLOR_BGR2GRAY), (360, 640), interpolation=cv.INTER_AREA)
        if prev is None:
            x, y, w, h = rect
            reference = f[y : y + h, x : x + w].copy()
            mask = np.zeros_like(f)
            mask[y : y + h, x : x + w] = 255
            p = cv.goodFeaturesToTrack(f, 60, 0.01, 4, mask=mask)
            if p is None or len(p) < 3:
                raise ValueError("need a more textured reference")
            start = len(p)
            orig = p.copy()
            center = np.array([x + w / 2, y + h / 2])
        else:
            # Discard points that do not round-trip back to their previous positions.
            q, ok, _ = cv.calcOpticalFlowPyrLK(prev, f, p, None)
            back, ok2, _ = cv.calcOpticalFlowPyrLK(f, prev, q, None)
            keep = ((ok * ok2) > 0) & (np.linalg.norm(p - back, axis=2) < 1.0)
            if keep.sum() < 3:
                break
            center += np.median(q[keep] - p[keep], axis=0)
            orig = orig[keep].reshape(-1, 1, 2)
            p = q[keep].reshape(-1, 1, 2)
        # Compare the initial patch against both a local search and the aligned view.
        prev = f
        cx, cy = center.astype(int)
        roi = f[max(0, cy - h) : cy + h, max(0, cx - w) : cx + w]
        matches = [0.0]
        for scale in (0.8, 1, 1.2, 1.4):
            patch = cv.resize(reference, None, fx=scale, fy=scale)
            if all(i >= j for i, j in zip(roi.shape, patch.shape)):
                matches.append(cv.minMaxLoc(cv.matchTemplate(roi, patch, cv.TM_CCOEFF_NORMED))[1])
        matrix, _ = cv.estimateAffinePartial2D(p, orig)
        if matrix is not None:
            matrix[:, 2] -= np.array([x, y])
            crop = cv.warpAffine(f, matrix, (w, h))
            matches.append(cv.matchTemplate(crop, reference, cv.TM_CCOEFF_NORMED)[0, 0])
        tracks.append((len(p) / start, max(matches)))

    if not tracks:
        raise ValueError("no decodable frames")
    return np.array(tracks + [(0.0, 0.0)] * max(0, total - len(tracks)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video")
    parser.add_argument("rect", type=int, nargs=4)
    args = parser.parse_args()
    scores = monitor(args.video, args.rect)
    weak = np.flatnonzero(scores[:, 1] < 0.5)
    print(
        json.dumps(
            dict(
                frames=len(scores),
                first_weak_frame=int(weak[0]) if len(weak) else None,
                weak_frames=len(weak),
                worst_frame=int(scores[:, 1].argmin()),
                min_similarity=round(float(scores[:, 1].min()), 3),
            )
        )
    )
