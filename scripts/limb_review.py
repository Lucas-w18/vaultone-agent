"""Check limb placement on a marked, upright humanoid. Never writes a rig."""
import argparse
import io
import json
import math
from pathlib import Path


LIMBS = ("arm_L", "arm_R", "leg_L", "leg_R")


def _point(p):
    return (isinstance(p, list) and len(p) == 3
            and all(type(v) in (float, int) and math.isfinite(v) for v in p))


def score(marks, predicted, height):
    """Score complete chains in the same world coordinates, without fitting to the marks."""
    if not math.isfinite(height) or height <= 0:
        raise ValueError("expected a positive finite height")
    for chains in (marks, predicted):
        if not isinstance(chains, dict) or chains.keys() - set(LIMBS):
            raise ValueError("expected named arm and leg chains")
        for chain in chains.values():
            if (not isinstance(chain, list) or len(chain) != 3 or not all(map(_point, chain))
                    or len(set(map(tuple, chain))) < 3):
                raise ValueError("expected three distinct finite XYZ points per limb")
    if marks.keys() != set(LIMBS):
        raise ValueError("mark all four limbs")
    errors = {name: [math.dist(a, b) / height for a, b in zip(marks[name], chain)]
              for name, chain in predicted.items()}
    distances = [e for chain in errors.values() for e in chain]
    return {"missing": sorted(marks.keys() - predicted.keys()), "errors": errors,
            "mean_detected": sum(distances) / len(distances) if distances else None,
            "within_5pct_of_12": sum(e <= .05 for e in distances),
            "whole_limbs_within_5pct_of_4": sum(max(chain) <= .05 for chain in errors.values())}


def estimate(vertices, faces):
    """Geometric baseline for separated limbs in an A or T pose. +Y up, +X character left."""
    import numpy as np

    if not len(vertices) or not np.isfinite(vertices).all():
        raise ValueError("expected finite mesh vertices")
    height = float(np.ptp(vertices[:, 1]))
    if height <= 0:
        raise ValueError("expected a positive mesh height")
    origin = np.array([0., vertices[:, 1].min(), 0.])
    v = (vertices - origin) / height
    triangles = v[faces]

    def section(axis, level):
        # Intersect edges with a plane. Extents are insensitive to duplicated UV seams.
        below = triangles[:, :, axis] < level
        a = triangles[below.any(axis=1) & ~below.all(axis=1)]
        b = np.roll(a, 1, axis=1)
        mask = (a[:, :, axis] < level) != (b[:, :, axis] < level)
        start = a[mask]
        delta = b[mask] - start
        t = (level - start[:, axis]) / delta[:, axis]
        return start + t[:, None] * delta

    def middle(points):
        return (points.max(axis=0) + points.min(axis=0)) / 2

    waist = section(1, .48)
    if not len(waist):
        return {}
    center = middle(waist)[0]
    leg_sections = [section(1, y) for y in (.38, .25, .09)]
    result = {}
    for side, sign in (("L", 1), ("R", -1)):
        # Each triangle contributes a pair of section endpoints. Reject a
        # skirt or solid base spanning the gap even if no vertex is central.
        leg = []
        for row in leg_sections:
            x = sign * (row[:, 0] - center)
            if (not (x > 0).any() or np.min(abs(x)) < .005
                    or np.any((x[::2] > 0) != (x[1::2] > 0))):
                break
            leg.append(middle(row[x > 0]))
        if len(leg) == 3:
            # Use thigh and shin centres away from the pelvis and feet.
            leg[0][1] = .46
            leg[2][1] = .06
            result["leg_" + side] = (np.array(leg) * height + origin).tolist()

        # Allow a hand beyond the wrist. Sample clear of the torso, then
        # extrapolate the upper-arm centre line back to the shoulder.
        reach = (sign * (v[:, 0] - center)).max()
        if reach < .30:
            continue
        wrist = reach - .08
        elbow = (.09 + wrist) / 2
        arm = []
        for x in (.13, elbow, wrist):
            column = section(0, center + sign * x)
            if not len(column) or column[:, 1].min() < .40 or np.ptp(column[:, 1]) > .18:
                break
            arm.append(middle(column))
        if len(arm) == 3:
            arm[0] += (arm[0] - arm[1]) * (.04 / (elbow - .13))
            result["arm_" + side] = (np.array(arm) * height + origin).tolist()
    return result


def main():
    import numpy as np
    import trimesh

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mesh", type=Path, help="trusted, self-contained local GLB in bind pose")
    parser.add_argument("marks", type=Path, help="reference limb JSON")
    parser.add_argument("--candidate", type=Path, help="score saved limb JSON instead of mesh sections")
    args = parser.parse_args()
    scene = trimesh.load_scene(io.BytesIO(args.mesh.read_bytes()), file_type="glb",
                               process=False, skip_materials=True, allow_remote=False)
    mesh = scene.to_mesh()
    if mesh.is_empty:
        parser.error("expected a nonempty triangle mesh")
    if args.candidate:
        predicted = json.loads(args.candidate.read_text(encoding="utf-8"))
    else:
        predicted = estimate(mesh.vertices, mesh.faces)
    marks = json.loads(args.marks.read_text(encoding="utf-8"))
    report = score(marks, predicted, float(np.ptp(mesh.vertices[:, 1])))
    print(json.dumps({"predicted": predicted, **report}, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
