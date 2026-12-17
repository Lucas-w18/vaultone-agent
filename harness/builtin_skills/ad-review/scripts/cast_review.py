"""Rank generated single-presenter stills against a cast reference for manual review."""
import argparse
import json
import math
from pathlib import Path

from harness.gpu import model_turn


def rank(reference, candidates, feature, similarity):
    anchor = feature(reference)
    if isinstance(anchor, str):
        raise ValueError(f"Reference {reference}: {anchor}")
    ranked, skipped = [], []
    for path in candidates:
        sample = feature(path)
        if isinstance(sample, str):
            skipped.append({"path": str(path), "reason": sample})
            continue
        score = similarity(anchor, sample)
        if not math.isfinite(score):
            skipped.append({"path": str(path), "reason": "invalid similarity"})
            continue
        # OpenCV Zoo's SFace example cutoff is only a cue to inspect the pair.
        ranked.append({"path": str(path), "cosine": score, "weak": score < 0.363})
    ranked.sort(key=lambda row: row["cosine"], reverse=True)
    return {"ranked": ranked, "skipped": skipped}


def review(models, reference, candidates):
    import cv2 as cv

    detector = cv.FaceDetectorYN.create(
        str(models / "face_detection_yunet_2023mar.onnx"), "", (320, 320), 0.8)
    recognizer = cv.FaceRecognizerSF.create(
        str(models / "face_recognition_sface_2021dec.onnx"), "")

    def feature(path):
        image = cv.imread(str(path))
        if image is None:
            return "unreadable image"
        height, width = image.shape[:2]
        scale = min(1, 960 / max(height, width))
        if scale < 1:
            image = cv.resize(image, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
        detector.setInputSize(image.shape[1::-1])
        _, faces = detector.detect(image)
        if faces is None or len(faces) != 1:
            return "expected exactly one visible face"
        aligned = recognizer.alignCrop(image, faces[0])
        return recognizer.feature(aligned).copy()

    return rank(reference, candidates, feature,
                lambda a, b: recognizer.match(a, b, cv.FaceRecognizerSF_FR_COSINE))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidates", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        import cv2
    except ImportError:
        parser.error("Install opencv-python-headless in the review environment")
    try:
        with model_turn():
            report = review(args.models, args.reference, args.candidates)
    except (ValueError, cv2.error) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))
    return 0 if report["ranked"] and not report["ranked"][0]["weak"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
