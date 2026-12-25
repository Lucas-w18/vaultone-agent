from types import SimpleNamespace

import pytest
from PIL import Image

from scripts.mesh_color import mesh_rgb, samples, summary

np = pytest.importorskip("numpy")


def test_paint_and_atlas_match_photo_without_lighting(tmp_path):
    photo = tmp_path / "photo.png"
    image = Image.new("RGB", (2, 2), "white")
    image.putpixel((0, 0), (220, 44, 30))
    image.putpixel((1, 1), (0, 0, 0))
    image.save(photo)
    _, rgb = samples(photo)
    expected = rgb[[0, 3]]
    paint = SimpleNamespace(material=SimpleNamespace(), vertex_attributes={"color": (expected / 255) ** 2.2})
    label, decoded = mesh_rgb(paint)
    assert label == "paint"
    np.testing.assert_allclose(decoded, expected)
    atlas = SimpleNamespace(material=SimpleNamespace(baseColorTexture=image), vertex_attributes={},
                            uv=np.array([[0., 1.], [1., 0.]]))
    label, texture = mesh_rgb(atlas)
    assert label == "texture"
    np.testing.assert_array_equal(texture, expected)
    assert summary(texture) == summary(decoded)
    assert "channel spread > 50=50.00%" in summary(texture)


def test_reject_ambiguous_or_missing_colour():
    visual = SimpleNamespace(material=SimpleNamespace(), vertex_attributes={})
    with pytest.raises(ValueError, match="vertex paint"):
        mesh_rgb(visual)
    visual.vertex_attributes["color"] = np.zeros((1, 3))
    visual.material.baseColorTexture = Image.new("RGB", (1, 1))
    with pytest.raises(ValueError, match="vertex paint"):
        mesh_rgb(visual)
    with pytest.raises(ValueError, match="non-finite"):
        summary([[0, np.nan, 0]])
