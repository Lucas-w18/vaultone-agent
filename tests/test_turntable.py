import pytest

from scripts import turntable


def test_orbit_loops_once_with_four_quarter_views():
    angles = list(turntable.views())
    assert len(angles) == 5 * 24
    assert angles[::30] == [0, 90, 180, 270]
    assert all((b - a) % 360 == 3 for a, b in zip(angles, angles[1:] + angles[:1]))


def test_orbit_rejects_external_scene_before_loading_renderer(tmp_path):
    source = tmp_path / "scene.gltf"
    source.touch()
    with pytest.raises(ValueError, match="GLB"):
        turntable.render(source, tmp_path / "frames", "ffmpeg")
    assert not (tmp_path / "frames").exists()
