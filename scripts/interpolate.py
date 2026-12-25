"""Prepare one constant-rate 12 fps cutaway for the 24 fps spot editor.

Requires opencv-python-headless and numpy. Writes lossless FFV1 video only, discarding any audio.
"""
import argparse
import os
import tempfile
from pathlib import Path

import cv2
import numpy as np


def midpoint(a, b, flow, grid):
    gray_a = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
    gray_b = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY)

    def warp(image, start, end):
        coords = grid - 0.5 * flow.calc(start, end, None)
        return cv2.remap(image, coords, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    left = warp(a, gray_a, gray_b)
    right = warp(b, gray_b, gray_a)
    return cv2.addWeighted(left, 0.5, right, 0.5, 0)


def convert(source, target, interpolate):
    if target.suffix.lower() != ".avi":
        raise ValueError("Use an .avi output")
    if target.exists():
        raise FileExistsError(target)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        staged = Path(folder) / "shot.avi"
        _render(source, staged, interpolate)
        os.link(staged, target)  # Publish only a complete shot, never overwrite another take.


def _render(source, target, interpolate):
    reader = cv2.VideoCapture(str(source))
    writer = cv2.VideoWriter()
    try:
        ok, prev = reader.read()
        fps = reader.get(cv2.CAP_PROP_FPS)
        if not ok or fps != 12:
            raise ValueError("Expected a readable 12 fps shot")
        h, w = prev.shape[:2]
        if w % 2 or h % 2 or min(w, h) < 32:
            raise ValueError("Use even dimensions of at least 32 pixels")
        if not writer.open(str(target), cv2.VideoWriter_fourcc(*"FFV1"), fps * 2, (w, h)):
            raise OSError("Cannot open FFV1 output")
        if interpolate:
            flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
            grid = np.dstack(np.meshgrid(np.arange(w), np.arange(h))).astype(np.float32)
        expected = int(reader.get(cv2.CAP_PROP_FRAME_COUNT))
        count = 0
        while True:
            count += 1
            writer.write(prev)
            ok, current = reader.read()
            if not ok:
                if expected > 0 and count != expected:
                    raise ValueError(f"Decoded {count} frames, expected {expected}")
                writer.write(prev)  # Preserve duration without extrapolating past the shot.
                break
            if current.shape != prev.shape:
                raise ValueError("Shot dimensions changed")
            writer.write(midpoint(prev, current, flow, grid) if interpolate else prev)
            prev = current
    finally:
        reader.release()
        writer.release()
    result = cv2.VideoCapture(str(target))
    try:
        if result.get(cv2.CAP_PROP_FRAME_COUNT) != 2 * count or result.get(cv2.CAP_PROP_FPS) != 24:
            raise OSError("Incomplete 24 fps output")
    finally:
        result.release()


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from harness.gpu import model_turn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--interpolate", action="store_true", help="Use DIS instead of repeating frames")
    args = parser.parse_args()
    with model_turn():
        convert(args.source, args.target, args.interpolate)
