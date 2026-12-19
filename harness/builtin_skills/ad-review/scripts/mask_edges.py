"""Compare same-size grayscale cutout masks with a hand-traced silhouette."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np


def read_mask(path):
    data = np.frombuffer(path.read_bytes(), np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED) if data.size else None
    if image is None or image.dtype != np.uint8:
        raise ValueError(f"{path} needs an 8-bit mask")
    if image.ndim == 3:
        if image.shape[2] != 3 or not (image == image[:, :, :1]).all():
            raise ValueError(f"{path} needs a grayscale mask, white on black")
        image = image[:, :, 0]
    mask = image >= 128
    if not mask.any() or mask.all():
        raise ValueError(f"{path} needs both foreground and background")
    return mask


def silhouette(mask):
    # Flood from outside the frame so enclosed holes don't distort the outer edge.
    filled = np.pad(mask.astype(np.uint8), 1)
    cv2.floodFill(filled, None, (0, 0), 2)
    holes = filled[1:-1, 1:-1] == 0
    solid = mask | holes
    interior = cv2.erode(solid.astype(np.uint8), np.ones((3, 3), np.uint8), borderValue=0)
    return solid & (interior == 0), holes


def compare(reference, candidate):
    if reference.shape != candidate.shape:
        raise ValueError("trace and candidate must have the same dimensions")
    ref_edge, ref_holes = silhouette(reference)
    edge, holes = silhouette(candidate)

    def distances(source, target):
        field = cv2.distanceTransform((~target).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        return field[source]

    errors = np.concatenate([distances(edge, ref_edge), distances(ref_edge, edge)])
    return {
        "iou": float((reference & candidate).sum() / (reference | candidate).sum()),
        "missing_pixels": int((reference & ~candidate).sum()),
        "extra_pixels": int((candidate & ~reference).sum()),
        "new_hole_pixels": int((holes & reference).sum()),
        "filled_hole_pixels": int((ref_holes & candidate).sum()),
        "edge_mean_px": float(errors.mean()),
        "edge_p95_px": float(np.percentile(errors, 95)),
        "edge_max_px": float(errors.max()),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("masks", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        trace = read_mask(args.trace)
        print(json.dumps([{"mask": str(p), **compare(trace, read_mask(p))} for p in args.masks], indent=2))
    except (OSError, ValueError, cv2.error) as exc:
        parser.error(str(exc))
