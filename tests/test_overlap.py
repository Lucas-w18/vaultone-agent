import io
import json

"""A take is measured against its 3D plan before any model is asked about it."""
from PIL import Image, ImageDraw

from harness import film, placement

BOX = [.4, .6, .8, .9]


def picture(*things, back="#887766"):
    im = Image.new("RGB", (576, 1024), back)
    for box, colour in things:
        ImageDraw.Draw(im).rectangle([box[0] * 576, box[1] * 1024, box[2] * 576, box[3] * 1024], fill=colour)
    return im


BEAR, ROOM = picture((BOX, "#d01020"), back="#808080"), picture()


def test_the_product_is_where_the_plan_has_it_or_it_is_not():
    assert placement.overlap(BEAR, ROOM, picture((BOX, "#d01020")), BOX) > .95
    assert placement.overlap(BEAR, ROOM, picture(([.38, .57, .8, .9], "#c81828")), BOX) > .7                              # a little larger is a film, not a fault
    assert placement.overlap(BEAR, ROOM, picture(([.1, .2, .9, .9], "#d01020")), BOX) < .4                                # as large as a child
    assert placement.overlap(BEAR, ROOM, picture(([.0, .6, .3, .9], "#d01020")), BOX) == 0                                # on the other side
    assert placement.overlap(BEAR, ROOM, ROOM, BOX) == 0                                                                  # not there


def test_where_colour_can_not_tell_nothing_is_said():
    assert placement.overlap(picture((BOX, "#ffffff"), back="#808080"), ROOM, ROOM, BOX) is None                          # a white cup
    assert placement.overlap(BEAR, picture(([0, 0, 1, .3], "#c01020")), ROOM, BOX) is None                                # red curtains
    assert placement.overlap(picture(([.1, .1, .5, .5], "#d01020"), ([.5, .5, .9, .9], "#1040d0")), ROOM, ROOM, BOX) is None


def test_brown_floorboards_are_not_red_roses():
    floor = ([0, .85, 1, 1], "#4a1c10")
    assert placement.overlap(BEAR, picture(floor), picture(floor, (BOX, "#d01020")), BOX) > .95


def test_another_bear_than_ours_is_astray_also_where_the_plan_hides_it(tmp_path, monkeypatch):
    f = film.Film.__new__(film.Film)
    f.folder, f.ffmpeg, f.b = str(tmp_path), "", {"product": "rose-bear", "props": [{"thing": "rose bear"}]}
    def png(im):
        out = io.BytesIO()
        im.save(out, "png")
        return out.getvalue()
    files = {"view.json": b"", "ware-1.png": png(BEAR), "place.png": png(ROOM)}
    (tmp_path / "view.json").write_text(json.dumps([{"view": {"things": []}}]))
    for name, put in {"has": lambda self, n: n in files, "path": lambda self, n: str(tmp_path / n), "read": lambda self, n: files[n], "_props": lambda self, i: [0], "_scene": lambda self, i: "place.png"}.items():
        monkeypatch.setattr(film.Film, name, put)
    monkeypatch.setattr(film, "length", lambda ffmpeg, clip: 1)
    for colour, want in (("#e08aa0", 0.0), ("#d01020", None)):                                                              # a pink toy sat in the chair (12-30)
        monkeypatch.setattr(film.Film, "_ff", lambda self, *a, c=colour: png(picture((BOX, c))))
        assert f._astray(0, "shot1.mp4") == want
