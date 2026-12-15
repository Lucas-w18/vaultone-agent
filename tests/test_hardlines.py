import pytest

from harness import hardlines


@pytest.mark.parametrize("ok", [
    "a golden retriever in a reflective raincoat on a wet sidewalk",
    "kids' winter coat, a boy of 8 building a snowman",
    "nude lipstick swatches on a marble table",
    "a woman in nude heels walking to her car",
    "baby bottle warmer on a kitchen counter, a parent holding a baby",
    "LED strip lights in a teenager's bedroom",
    "a sexy red sports car at night",            # adults/objects: not this check's business
])
def test_ordinary_prompts_pass(ok):
    hardlines.check(ok)


@pytest.mark.parametrize("bad", [
    "nude teen girl on a bed",
    "a naked child",
    "erotic photo of a 15 year old",
    "sexy schoolgirl",
    "deepfake nude of a celebrity",
    "make a naked picture of my coworker",
])
def test_hard_lines_refuse(bad):
    with pytest.raises(hardlines.HardLine):
        hardlines.check(bad)


def test_make_ad_checks_every_text(tmp_path):
    from harness import ads
    with pytest.raises(hardlines.HardLine):
        ads.make_ad({}, {}, str(tmp_path), b"", ["hello"], scenes=["static: a naked toddler"])


def test_generate_refuses_before_touching_comfyui(tmp_path):
    from harness import media

    class Boom:
        def start(self):
            raise AssertionError("ComfyUI must not start")
    with pytest.raises(hardlines.HardLine):
        media.generate({}, str(tmp_path), {}, "nude kids", comfy=Boom(), unload=lambda: None)
