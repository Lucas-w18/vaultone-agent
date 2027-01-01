"""film_from_3d: the film keeps the 3D clip's movement, takes the still's colours, and picture and sound agree in length."""
import io
import subprocess

import pytest
from PIL import Image, ImageStat

from harness import ads, media, previz, qa, workflows
from harness.tools import Dispatcher


@pytest.fixture
def ffmpeg():
    if not (ff := ads.find_ffmpeg({})):
        pytest.skip("needs ffmpeg")
    return ff


def clip(ffmpeg, path, seconds, size="320x180", colour="gray"):
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", f"color={colour}:s={size}:r=24:d={seconds}", "-pix_fmt",
                    "yuv420p", str(path)], check=True)
    return str(path)


class Comfy:
    url = "http://x"

    def __init__(self, still):
        self.still, self.sent, self.graphs, self.freed = still, {}, [], 0

    def start(self): pass
    def stop(self): pass
    def free(self): self.freed += 1

    def upload(self, data, name):
        self.sent[name] = data
        return name

    def run(self, graph):
        self.graphs.append(graph)
        return [len(self.graphs)]

    def fetch(self, which):
        return b"FILM" if "clip_in" in self.graphs[which - 1] else self.still


@pytest.fixture
def judge(monkeypatch):
    """The placement check, answering from a list; when that is empty every still is right."""
    says = []
    monkeypatch.setattr(media, "available_models", lambda cfg: {*workflows.LTX, *workflows.QWEN_EDIT})
    monkeypatch.setattr(media, "unload_llms", lambda: None)
    monkeypatch.setattr(qa, "unload", lambda: None)
    monkeypatch.setattr(qa, "ask", lambda images, prompt: says.pop(0) if says else {"ok": True, "problem": ""})
    return says


def test_the_film_is_painted_over_the_clip_in_the_stills_colours(ffmpeg, tmp_path, judge):
    buf = io.BytesIO()
    Image.new("RGB", (64, 36), (150, 60, 40)).save(buf, "PNG")
    c = Comfy(buf.getvalue())
    film, still = previz.film({}, ffmpeg, str(tmp_path), clip(ffmpeg, tmp_path / "blocks.mp4", 3), "A brick alley", "The camera moves",
                              [{"figure": "the red figure", "becomes": "a nurse."}], [buf.getvalue()], comfy=c)
    asked = str(c.graphs[0])
    assert "Replace the red figure with a nurse, in exactly the same spot" in asked and "Exactly 1 person in the picture" in asked
    assert (tmp_path / film).read_bytes() == b"FILM" and (tmp_path / still).read_bytes() == c.still and c.freed == 1
    paint = c.graphs[-1]
    assert paint["empty"]["class_type"] == "VAEEncode" and paint["clip_in"]["inputs"]["file"] == "previz-clip.mp4"
    assert paint["s1_sigmas"]["inputs"]["sigmas"].startswith("0.975, 0.909375")
    assert paint["first"]["inputs"]["strength"] == 1.0
    assert paint["sound"]["inputs"]["frames_number"] == 65                       # 72 frames in, 65 can be made
    seen = tmp_path / "seen.mp4"
    seen.write_bytes(c.sent["previz-clip.mp4"])
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(seen), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    assert len(raw) == 65 * 960 * 544 * 3
    mean = ImageStat.Stat(Image.frombytes("RGB", (960, 544), raw[-960 * 544 * 3:])).mean
    assert all(abs(a - b) < 8 for a, b in zip(mean, (150, 60, 40), strict=True))


def test_a_still_with_someone_in_the_wrong_place_is_redrawn_and_never_filmed(ffmpeg, tmp_path, judge):
    buf = io.BytesIO()
    Image.new("RGB", (64, 36)).save(buf, "PNG")
    blocks = clip(ffmpeg, tmp_path / "blocks.mp4", 1)
    wrong = {"ok": False, "problem": "the man is on the right", "fix": "The man stands at the left edge."}
    judge += [wrong] * 3
    c = Comfy(buf.getvalue())
    previz.film({}, ffmpeg, str(tmp_path), blocks, "a", "b", comfy=c)
    assert len(c.graphs) == 7 and "stands at the left edge" in str(c.graphs[3]) and "left edge" not in str(c.graphs[0])
    judge += [wrong] * 6
    c = Comfy(buf.getvalue())
    with pytest.raises(ValueError, match="the man is on the right"):
        previz.film({}, ffmpeg, str(tmp_path), blocks, "a", "b", comfy=c)
    assert len(list((tmp_path / "media").glob("*refused*.png"))) == 3
    assert c.freed == 1 and not any("clip_in" in g for g in c.graphs)


def test_a_clip_that_is_no_single_shot_is_refused_before_anything_loads(ffmpeg, tmp_path):
    with pytest.raises(ValueError, match="one clip per shot"):
        previz.film({}, ffmpeg, str(tmp_path), clip(ffmpeg, tmp_path / "long.mp4", 14), "x", "y", comfy=None)
    (tmp_path / "no.mp4").write_text("no")
    with pytest.raises(ValueError, match="not a video"):
        previz.film({}, ffmpeg, str(tmp_path), str(tmp_path / "no.mp4"), "x", "y")


def test_without_a_clip_to_follow_the_video_graph_is_as_before(monkeypatch):
    monkeypatch.setattr(media, "available_models", lambda cfg: set(workflows.LTX))
    g = workflows.ltx({}, "a.png", "x", 5, 704, 1280)
    assert g["empty"]["class_type"] == "EmptyLTXVLatentVideo" and "clip_in" not in g
    assert g["s1_sigmas"]["inputs"]["sigmas"] == "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"


def test_the_tool_is_offered_where_ads_can_be_made(tmp_path):
    have = lambda **k: Dispatcher(str(tmp_path), None, jail=str(tmp_path), allowed_tools=("film_from_3d",), **k).specs()   # noqa: E731
    assert not have() and [s["name"] for s in have(media={"x": 1}, ads={"ffmpeg": "f"})] == ["film_from_3d"]


def test_a_character_sheet_has_one_large_face_and_the_small_one_painted_out():
    from PIL import ImageDraw

    def person(colour):
        im = Image.new("RGB", (300, 520), (120, 120, 120))
        d = ImageDraw.Draw(im)
        d.rectangle((120, 100, 180, 480), fill=(20, 40, 120))
        d.ellipse((130, 40, 170, 100), fill=colour)
        b = io.BytesIO()
        im.save(b, "PNG")
        return b.getvalue()
    face = io.BytesIO()
    Image.new("RGB", (400, 500), (230, 180, 150)).save(face, "PNG")
    page = Image.open(io.BytesIO(previz.lay_out(face.getvalue(), person((255, 0, 0)), person((0, 255, 0)))))
    assert page.size == (1536, 864) and page.getpixel((300, 400)) == (230, 180, 150)
    reds = lambda box: sum(1 for p in page.crop(box).getdata() if p[0] > 200 and p[1] < 60)          # noqa: E731
    greens = lambda box: sum(1 for p in page.crop(box).getdata() if p[1] > 200 and p[0] < 60)        # noqa: E731
    front, back = (680, 0, 1100, 864), (1110, 0, 1536, 864)
    assert greens(back) > 2000 and reds(front) < greens(back) * 0.6 and reds(back) == 0


def test_the_face_on_a_character_sheet_is_a_close_up_on_grey_whatever_was_behind_it():
    from PIL import ImageDraw
    face, mask = Image.new("RGB", (896, 1152), (20, 60, 200)), Image.new("L", (896, 1152), 0)          # a small figure down to its hips, in a blue room
    for im, skin, shirt in ((face, (230, 180, 150), (200, 30, 30)), (mask, 255, 255)):
        d = ImageDraw.Draw(im)
        d.rectangle((400, 250, 500, 400), fill=skin)
        d.ellipse((350, 100, 550, 350), fill=skin)
        d.rectangle((200, 390, 700, 1152), fill=shirt)

    def png(im):
        b = io.BytesIO()
        im.save(b, "PNG")
        return b.getvalue()
    body, whole = png(Image.new("RGB", (300, 520), (90, 90, 90))), png(Image.new("L", (300, 520), 255))
    page = Image.open(io.BytesIO(previz.lay_out(png(face), body, body, masks=(whole, whole, png(mask))))).crop((0, 0, 676, 864))
    left = list(page.getdata())
    assert page.getpixel((5, 5)) == (128, 128, 128) and not any(p[2] > 180 for p in left)
    skin = sum(p[0] > 220 for p in left) / len(left)
    assert skin > .3 and sum(p[0] > 180 and p[1] < 60 for p in left) < len(left) * .3, skin


def test_who_sits_on_something_sits_at_its_height():
    from harness import crew
    sofa = {"thing": "sofa", "x": -1.2, "z": -.8, "w": 2.2, "h": .45, "d": .9, "y": 0, "turn": 0}
    stool = {**sofa, "thing": "bar stool", "x": 3, "w": .4, "h": .75}
    shots = crew._seated([{"marks": [{"who": "a", "x": -.85, "z": -.8, "y": .35, "pose": "sit", "to": {"face": 20, "y": .35}}, {"who": "b", "x": 3, "z": -.8, "y": 0, "pose": "sit"},
                                     {"who": "c", "x": -.85, "z": -.8, "y": .45, "pose": "stand"}]}], [sofa, stool])
    a, b, c = shots[0]["marks"]
    assert (a["y"], a["to"]["y"], b["y"], c["y"]) == (0, 0, .3, .45)


def test_a_decoder_failure_after_one_frame_does_not_pass_as_a_clip(monkeypatch):
    from types import SimpleNamespace
    still = io.BytesIO()
    Image.new("RGB", (8, 8)).save(still, "PNG")
    reader = SimpleNamespace(stdout=io.BytesIO(bytes(192)), wait=lambda: 1, returncode=1)
    writer = SimpleNamespace(stdin=io.BytesIO(), wait=lambda: 0, returncode=0)
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: reader if "stdout" in kw else writer)
    with pytest.raises(RuntimeError, match="clip"):
        previz.tint("ffmpeg", "broken.mp4", still.getvalue(), "out.mp4", 8, 8, 2)


def test_the_decoder_is_reaped_even_when_the_encoder_cannot_start(monkeypatch):
    from types import SimpleNamespace
    still, waited = io.BytesIO(), []
    Image.new("RGB", (8, 8)).save(still, "PNG")
    reader = SimpleNamespace(stdout=io.BytesIO(), wait=lambda: waited.append(True))

    def launch(cmd, **kw):
        if "stdout" in kw:
            return reader
        raise OSError("too many open files")
    monkeypatch.setattr(subprocess, "Popen", launch)
    with pytest.raises(OSError):
        previz.tint("ffmpeg", "clip.mp4", still.getvalue(), "out.mp4", 8, 8, 2)
    assert reader.stdout.closed and waited
