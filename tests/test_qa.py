

def test_framed_catches_a_photo_boxed_in_white_and_a_pasted_cutout_but_not_a_plain_sky():
    import io

    from PIL import Image, ImageDraw

    from harness import qa

    def png(draw):
        im = Image.new("RGB", (768, 1344), "white")
        draw(ImageDraw.Draw(im))
        b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()

    def noise(d, top, bottom):                   # a busy photo between two rows
        import random
        r = random.Random(1)
        for y in range(top, bottom, 4):
            for x in range(0, 768, 4):
                v = r.randrange(40, 200); d.rectangle((x, y, x + 3, y + 3), fill=(v, v, v))

    boxed = png(lambda d: noise(d, 300, 1000))                                   # white card above and below
    cutout = png(lambda d: noise(d, 200, 1344))                                   # paper white at the top only
    sky = png(lambda d: (d.rectangle((0, 0, 768, 300), fill=(210, 225, 238)), noise(d, 300, 1344)))
    full = png(lambda d: noise(d, 0, 1344))
    assert not qa.framed(boxed)["ok"] and "fills the whole" in qa.framed(boxed)["fix"]
    assert not qa.framed(cutout)["ok"]
    assert qa.framed(sky)["ok"] and qa.framed(full)["ok"]


def test_still_rejects_a_boxed_photo_before_asking_any_model(monkeypatch):
    from harness import qa
    monkeypatch.setattr(qa, "framed", lambda png: {"ok": False, "problem": "boxed", "fix": "fill"})
    monkeypatch.setattr(qa, "bodies", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked a model")))
    assert qa.still(b"x", "a scene")["problem"] == "boxed"


def test_a_product_cut_out_on_white_is_not_failed_for_its_white(monkeypatch):
    from harness import qa
    monkeypatch.setattr(qa, "framed", lambda png: (_ for _ in ()).throw(AssertionError("band check on a cut-out")))
    monkeypatch.setattr(qa, "bodies", lambda *a, **k: {"ok": True, "problem": ""})
    monkeypatch.setattr(qa, "ask", lambda *a, **k: {"ok": True, "problem": ""})
    assert qa.still(b"x", "the product alone on white", scene_photo=False)["ok"]
