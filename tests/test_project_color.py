import pytest

np = pytest.importorskip("numpy")

from scripts.project_color import align, project, review, seam_report


def test_fit_mask_excludes_background_and_preserves_black_detail():
    photo = np.full((3, 5, 3), 255, dtype=np.uint8)
    mask = np.zeros((3, 5), dtype=np.uint8)
    mask[1, [1, 3]] = 255
    photo[1, 1] = (200, 0, 0)
    photo[1, 3] = 0
    depth = np.zeros((4, 8))
    depth[1:3, 1:7] = 3
    ref = align(photo, mask, depth)
    assert not ref[:, :, 1:3].any()
    assert ref[1, 1].tolist() == [200, 0, 0, 255]
    assert ref[2, 6].tolist() == [0, 0, 0, 255]
    assert ref[2, 3, 3] < 128
    assert not ref[0].any()
    with pytest.raises(ValueError, match="dimensions"):
        align(photo, mask[:-1], depth)
    with pytest.raises(ValueError, match="empty"):
        align(photo, mask * 0, depth)


def test_masked_occluded_and_missing_samples_keep_original_colour():
    base = np.full((5, 5, 3), 70, dtype=np.uint8)
    depth = np.full((5, 5), 3.)
    source = depth.copy()
    ref = np.full((5, 5, 4), 255, dtype=np.uint8)
    ref[0, :, 3] = 0
    source[1] = 2
    source[2] = 0
    depth[3] = 0
    result, covered = project(base, depth, ref, source, 0, 100, 3)
    assert not covered[:4].any() and covered[4].all()
    assert (result[:4] == 70).all() and (result[4] == 255).all()
    assert (base == 70).all()


@pytest.mark.parametrize("yaw, x", [(60, 6), (-60, 2)])
def test_side_camera_sees_the_correct_side_and_cannot_paint_through(yaw, x):
    # Target centre is 0.3 units toward the side camera. In the front
    # camera it is at depth 2.85 and rounds to two pixels off centre.
    base = np.zeros((9, 9, 3), dtype=np.uint8)
    depth = np.zeros((9, 9))
    depth[3:6, 3:6] = 2.7
    source = np.zeros_like(depth)
    source[4, x] = 2.85
    ref = np.zeros((9, 9, 4), dtype=np.uint8)
    ref[4, x] = [220, 10, 5, 255]
    result, covered = project(base, depth, ref, source, yaw, 20, 3)
    assert result[4, 4].tolist() == [220, 10, 5]
    assert covered[4, 4]
    source[4, x] = 2
    _, behind = project(base, depth, ref, source, yaw, 20, 3)
    assert not behind.any()
    ref[4, 4] = [220, 10, 5, 255]
    # An open sheet seen from behind can pass the depth test alone.
    source[4, 4] = 3.3
    rear, covered = project(base, depth, ref, source, 180, 20, 3)
    assert not covered.any() and not rear.any()


def test_seam_counts_both_axes_and_ignores_background():
    base = np.zeros((2, 2, 3), dtype=np.uint8)
    base[0, 0] = 10
    projected = base.copy()
    projected[0, 0] = [200, 100, 0]
    covered = np.array([[True, False], [False, False]])
    foreground = np.ones_like(covered)
    assert seam_report(base, projected, foreground, covered) == "2 boundary pairs, mean channel step 10.00 -> 100.00"
    assert seam_report(base, projected, covered, covered) == "no internal boundary"


def test_only_local_glb(tmp_path):
    with pytest.raises(ValueError, match="local"):
        review(tmp_path / "missing.glb", None, None, tmp_path, 0)
