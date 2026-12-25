"""Pictures on their way to a model."""
import pytest


def test_an_area_of_a_picture_is_shown_enlarged():
    import io

    from PIL import Image

    from harness import media
    im = Image.new("RGB", (400, 200), "white")
    im.paste("red", (200, 100, 400, 200))
    buf = io.BytesIO()
    im.save(buf, "PNG")

    def size_and_colour(area):
        got = Image.open(io.BytesIO(media.crop(buf.getvalue(), area)))
        return got.size, got.getpixel((got.width // 2, got.height // 2))
    assert size_and_colour("bottom right") == ((200, 100), (255, 0, 0))
    assert size_and_colour("top left") == ((200, 100), (255, 255, 255))
    assert size_and_colour("middle")[0] == (200, 100) and size_and_colour("top")[0] == (400, 100) and size_and_colour("right")[0] == (200, 200)
    assert size_and_colour("Bottom-Right")[1] == (255, 0, 0)
    with pytest.raises(ValueError, match="corner"):
        media.crop(buf.getvalue(), "face")
