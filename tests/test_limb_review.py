import pytest

from scripts.limb_review import LIMBS, estimate, score


def marks():
    return {name: [[i, j, 0] for j in range(3)] for i, name in enumerate(LIMBS)}


def test_missing_chains_count_as_misses_and_side_swaps_are_not_realigned():
    guess = marks()
    del guess["arm_L"]
    guess["leg_L"], guess["leg_R"] = guess["leg_R"], guess["leg_L"]
    guess["arm_R"][0][2] = .5
    report = score(marks(), guess, 10)
    assert report["missing"] == ["arm_L"]
    assert report["within_5pct_of_12"] == 3
    assert report["whole_limbs_within_5pct_of_4"] == 1
    assert report["mean_detected"] == pytest.approx(.65 / 9)
    assert score(marks(), {}, 10)["mean_detected"] is None


def test_require_complete_finite_marks_and_valid_predictions():
    with pytest.raises(ValueError, match="four"):
        score({}, marks(), 1)
    for bad in ({"tail": []}, {"arm_L": [[0, 0, 0]] * 3}, {"arm_R": [[0, 1, float("nan")]] * 3}):
        with pytest.raises(ValueError):
            score(marks(), bad, 1)
    with pytest.raises(ValueError, match="height"):
        score(marks(), marks(), 0)


def test_sections_handle_scale_offset_missing_arm_and_fused_legs():
    np = pytest.importorskip("numpy")
    # Rectangular torso, legs and one extended arm. No skin or joint inputs.
    def box(x1, x2, y1, y2):
        a, b, c, d = [[x, y, 0] for x in (x1, x2) for y in (y1, y2)]
        return [[a, b, c], [b, c, d]]

    def infer(triangles):
        vertices = np.array(triangles).reshape(-1, 3) * 10 + [12, 20, -4]
        return estimate(vertices, np.arange(len(vertices)).reshape(-1, 3))

    body = box(-.08, .08, .42, 1) + box(.08, .45, .75, .85)
    result = infer(body + box(.02, .09, 0, .45) + box(-.09, -.02, 0, .45))
    assert set(result) == {"leg_L", "leg_R", "arm_L"}
    assert result["arm_L"][1] == pytest.approx([14.3, 28, -4])
    assert result["leg_R"][1] == pytest.approx([11.45, 22.5, -4])
    assert set(infer(body + box(-.09, .09, 0, .45))) == {"arm_L"}
