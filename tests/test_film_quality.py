"""The strongest files a job has are the ones it uses, and a spoken take is kept for its lips."""
from harness import crew, film, lipsync, media, qa, workflows


def test_the_full_models_are_used_where_they_are_installed(monkeypatch):
    have = {*workflows.Z_IMAGE, *workflows.QWEN_EDIT, workflows.Z_CONTROL}
    small = workflows.shaped("d.png", "x", 1344, 752, have=have)
    assert small["unet"]["inputs"]["unet_name"] == workflows.Z_IMAGE[0] and small["held"]["inputs"]["strength"] == .75
    have |= {workflows.Z_FULL, workflows.Z_LITE, workflows.QWEN_FULL}
    g = workflows.shaped("d.png", "x", 1344, 752, have=have)
    assert g["unet"]["inputs"]["unet_name"] == workflows.Z_FULL and g["patch"]["inputs"]["name"] == workflows.Z_LITE
    assert (g["held"]["inputs"]["strength"], g["held"]["inputs"]["end_percent"]) == (1, 1)
    monkeypatch.setattr(media, "available_models", lambda cfg: have)
    quick, fine = workflows.scene({}, "a.png", "x"), workflows.scene({}, "a.png", "x", steps=film.FINE)
    assert (quick["run"]["inputs"]["steps"], quick["run"]["inputs"]["cfg"]) == (4, 1)
    assert (fine["run"]["inputs"]["steps"], fine["run"]["inputs"]["cfg"]) == (film.FINE, 4) and fine["unet"]["inputs"]["unet_name"] == workflows.QWEN_FULL


def test_the_production_recipe_is_wired_through_and_left_out_where_it_cannot_work(monkeypatch):
    monkeypatch.setattr(media, "available_models", lambda cfg: {*workflows.LTX, workflows.LTX_DETAIL})
    have = media.available_models({})
    g = workflows.ltx_fine(workflows.ltx({}, "a.png", "x"), have)
    for name, node in g.items():                                  # every wire ends at a node that exists
        for v in node["inputs"].values():
            assert not (isinstance(v, list) and len(v) == 2 and isinstance(v[1], int)) or v[0] in g, (name, v)
    assert g["s2_guide"]["inputs"]["model"] == ["detail", 0] and g["decode"]["inputs"]["samples"] == ["crop2", 2]
    plain = workflows.ltx({}, "a.png", "x", last="b.png")
    assert "k1" not in workflows.ltx_fine(plain, have) and "k1" not in workflows.ltx_fine(workflows.ltx({}, "a.png", "x"), set(workflows.LTX))


def test_of_two_spoken_takes_the_one_with_the_better_lips_stays(tmp_path, monkeypatch):
    monkeypatch.setattr(film, "SPEAK", 1)                         # what the editor sends back is another matter than the first round
    import json
    b = crew.read(json.dumps({"cast": [{"id": "a", "look": "x"}], "place": {"look": "a bar"}, "shots": [{"size": "close-up", "who": ["a"], "line": "Hello there", "action": "x", "seconds": 3}]}))
    for one, second, kept in ((3.0, 9.0, b"take2"), (3.0, 1.0, b"take1"), (None, 1.0, b"take1")):      # None: refused for its picture, its lips not measured
        d = tmp_path / f"{one}-{second}"
        film.Film.begin(str(d), b, False)
        f, made, scores = film.Film(str(d), {}, "ffmpeg", comfy=type("C", (), {"stop": lambda s: None, "start": lambda s: None})()), [], [*([one] if one else [None, None]), second]
        f._up = True
        f.write("still1.png", b"x")
        monkeypatch.setattr(media, "available_models", lambda cfg: set())
        monkeypatch.setattr(workflows, "ltx", lambda *a, **k: {})
        monkeypatch.setattr(f, "run", lambda g, made=made: made.append(1) or f"take{len(made)}".encode())
        f._comfy.upload = lambda data, name: name
        monkeypatch.setattr(f, "_ff", lambda *a: b"")
        monkeypatch.setattr(f, "_lips", lambda n, scores=scores: {"conf": v, "offset": 0} if (v := scores.pop(0)) else None)
        monkeypatch.setattr(f, "score", lambda: None)
        monkeypatch.setattr(f, "cut", lambda: None)
        monkeypatch.setattr(qa, "ask", lambda pics, q, one=one: {"ok": bool(one), "problem": ""})
        monkeypatch.setattr(qa, "unload", lambda: None)
        monkeypatch.setattr(media, "unload_llms", lambda: None)
        assert not lipsync.good({"conf": 1.0, "offset": 0})
        f.shoot()
        assert len(made) == (2 if not lipsync.good({"conf": 3.0, "offset": 0}) else 1)
        if len(made) == 2:
            assert f.read("shot1.mp4") == kept


def test_the_actor_step_gets_only_those_whose_face_is_seen_in_one_pass_and_needs_its_switch(tmp_path, monkeypatch):
    import json
    b = crew.read(json.dumps({"cast": [{"id": "mia", "look": "a tired waitress with copper hair, a mint dress"}, {"id": "ray", "look": "a driver, a navy jacket"}],
                              "place": {"look": "a bar"}, "shots": [{"size": "medium shot", "who": ["mia", "ray"], "action": "x", "seconds": 3}]}))
    film.Film.begin(str(tmp_path), b, False)
    f, ran = film.Film(str(tmp_path), {}, "ffmpeg", comfy=type("C", (), {"upload": lambda s, data, name: name, "start": lambda s: None, "stop": lambda s: None})()), []
    f._up = True
    for x in ("depth1.png", "cast-mia.png", "cast-ray.png"):
        f.write(x, b"x")
    f.write("view.json", json.dumps([{"people": [{"who": "mia", "sees": "front", "x": .5, "in": True}, {"who": "ray", "sees": "back", "x": .7, "in": True}]}]).encode())
    have = {*workflows.Z_IMAGE, workflows.Z_FULL, workflows.Z_LITE, *workflows.FLUX3}
    monkeypatch.setattr(media, "available_models", lambda cfg: have)
    monkeypatch.setattr(f, "run", lambda g: ran.append(g) or b"png")
    monkeypatch.setattr(f, "_actors", lambda n, png: ran.append("faces") or png)
    monkeypatch.delenv("VAULTONE_FLUX3", raising=False)
    assert not f._in_one_go()                                     # its licence has conditions: nobody gets it without asking for it
    f._draw(0, 0, "")
    assert ran[1:] == ["faces"]
    ran.clear()
    f.cfg = {"flux3": True}
    assert f._in_one_go()
    f._cast(0, f._framed(0))
    assert len(ran) == 2
    g = ran[1]
    assert [v["inputs"]["image"] for v in g.values() if v["class_type"] == "LoadImage"] == ["film-framed.png", "film-cast-mia.png"]
    text = g["pos"]["inputs"]["text"]
    assert "The tired waitress in the middle, facing us, becomes the person from image 2" in text and "Everybody else is not touched" in text and "navy" not in text
    for name, node in g.items():
        for v in node["inputs"].values():
            assert not (isinstance(v, list) and len(v) == 2 and isinstance(v[1], int)) or v[0] in g, (name, v)


def _wired(g):
    for name, node in g.items():
        for v in node["inputs"].values():
            assert not (isinstance(v, list) and len(v) == 2 and isinstance(v[1], int) and isinstance(v[0], str)) or v[0] in g, (name, v)


def test_a_take_keeps_the_cast_and_the_place_in_view_where_the_model_for_it_is_installed(tmp_path, monkeypatch):
    import io
    import json

    from PIL import Image
    b = crew.read(json.dumps({"cast": [{"id": "mia", "look": "a waitress with copper hair"}, {"id": "ray", "look": "a driver"}], "place": {"look": "a small diner"},
                              "shots": [{"size": "medium shot", "who": ["mia", "ray"], "action": "x", "seconds": 3}]}))
    film.Film.begin(str(tmp_path), b, False)
    up = {}
    f = film.Film(str(tmp_path), {}, "ffmpeg", comfy=type("C", (), {"upload": lambda s, data, name: up.update({name: data}) or name, "start": lambda s: None})())
    f._up = True
    page = io.BytesIO()
    Image.new("RGB", (1536, 864)).save(page, "PNG")
    for x in ("cast-mia.png", "cast-ray.png", "place.png"):
        f.write(x, page.getvalue())
    have = {*workflows.LTX, workflows.LTX_DETAIL, workflows.LTX_CAST}
    monkeypatch.setattr(media, "available_models", lambda cfg: have)
    plain = f._take(0, b"first", {}, seed=1)                      # the weights without their nodes: as before
    assert "cast" not in plain and "k1" in plain
    monkeypatch.setattr(media, "has_nodes", lambda cfg, pack: True)
    alone = f._take(0, b"first", {}, seed=1)                      # nothing holds it: the figure on the sheet would step into the shot
    assert "cast" not in alone and "Image 1" not in json.dumps(alone)
    monkeypatch.setattr(f, "_ff", lambda *a: f.write("waiting.mp4", b"guide"))
    g = f._take(0, b"first", {"follow": "guide.mp4", "hold": 1.0, "freedom": 0.95}, seed=1)
    _wired(g)
    assert "k1" not in g and g["s2_guide"]["inputs"]["model"] == ["cast", 0] and g["decode"]["inputs"]["samples"] == ["out2", 2]
    assert g["in1"]["inputs"]["pic2"] == ["who1", 0] and "pic3" not in g["in1"]["inputs"] and g["in1"]["inputs"]["background"] == ["where", 0]
    assert Image.open(io.BytesIO(up["film-face-mia.png"])).size == (676, 864)
    text = json.dumps(g)
    assert "Image 1: A waitress with copper hair." in text and "Image 3: Scene, the empty place, A small diner." in text


def test_a_character_is_cast_by_ideogram_where_it_is_switched_on_and_the_back_sees_the_front(monkeypatch):
    from harness import previz
    have = {*workflows.IDEOGRAM, *workflows.Z_IMAGE, *workflows.QWEN_EDIT}
    monkeypatch.setattr(media, "available_models", lambda cfg: have)
    monkeypatch.setattr(previz, "lay_out", lambda face, *bodies, masks: b"sheet")
    monkeypatch.delenv("VAULTONE_IDEOGRAM", raising=False)
    ran = []
    c = type("C", (), {"upload": lambda s, data, name: name, "run": lambda s, g: ran.append(g) or ["x"], "fetch": lambda s, x: b"png"})()
    pictures = lambda g: [v["inputs"]["image"] for v in g.values() if v["class_type"] == "LoadImage"]          # noqa: E731
    previz.character_sheet({}, c, "a man of 28")
    assert not any("Ideogram" in v["class_type"] for g in ran for v in g.values())
    ran.clear()
    previz.character_sheet({"ideogram": True}, c, "a man of 28")
    assert [pictures(g) for g in ran] == [[], ["sheet-face.png"], ["sheet-face.png", "sheet-front.png"]]
    for g in ran:
        _wired(g)


def test_the_music_can_come_in_with_a_later_shot(tmp_path):
    import json
    for said, shot in ((2, 1), ("2", 1), (9, 0), ("soon", 0), (None, 0)):
        b = crew.read(json.dumps({"cast": [], "place": {"look": "a bar"}, "score": {"from": said}, "shots": [{"size": "wide shot", "action": "x", "seconds": 3}] * 2}))
        film.Film.begin(str(tmp_path / f"{said}"), b, False)
        assert film.Film(str(tmp_path / f"{said}"), {}, "ffmpeg").enters() == shot


def test_marks_on_the_skin_are_for_casting_only():
    assert crew.plain("a man of 28, a beard, close-cropped hair and an old scar through one eyebrow, a grey overall") == "a man of 28, a beard, close-cropped hair, a grey overall"
    assert crew.plain("a woman with freckles, a mint dress") == "a woman with freckles, a mint dress" and crew.plain("a man with a scar") == "a man with a scar"


def test_a_shot_uses_the_head_that_is_turned_its_way_and_the_things_the_story_is_about(tmp_path, monkeypatch):
    import json

    from harness import previz
    b = crew.read(json.dumps({"cast": [{"id": "dan", "look": "a man of 28"}], "place": {"look": "a workshop"}, "set": [{"thing": "old radio", "w": .5, "h": .3, "d": .3}, {"thing": "bench"}],
                              "props": [{"thing": "old radio", "look": "a walnut table radio"}, {"thing": "not in the set", "look": "x"}],
                              "shots": [{"size": "medium shot", "who": ["dan"], "action": "x", "seconds": 3}, {"size": "close-up", "who": [], "focus": "old radio", "action": "it glows", "seconds": 3}]}))
    assert [p["thing"] for p in b["props"]] == ["old radio"]
    film.Film.begin(str(tmp_path), b, False)
    f, ran = film.Film(str(tmp_path), {}, "ffmpeg", comfy=type("C", (), {"upload": lambda s, data, name: name, "start": lambda s: None})()), []
    f._up = True
    radio = {"view": {"things": [{"thing": "old radio", "share": .1, "side": "right"}]}}
    f.write("view.json", json.dumps([{"people": [{"who": "dan", "sees": "three-quarter left", "x": .5, "in": True}], **radio}, {"people": [], **radio}]).encode())
    for x in ("cast-dan.png", "prop-1.png"):
        f.write(x, b"x")
    turns = []
    monkeypatch.setattr(previz, "turned", lambda cfg, c, sheet, side: turns.append(side) or b"side")
    monkeypatch.setattr(f, "run", lambda g: ran.append(g) or b"png")
    pictures = lambda g: [v["inputs"]["image"] for v in g.values() if v["class_type"] == "LoadImage"]          # noqa: E731
    f._cast(0, b"x")
    f._cast(0, b"x")
    f._cast(1, b"x")
    assert turns == ["three-quarter left"]                        # drawn once
    assert pictures(ran[1]) == ["film-framed.png", "film-side-dan-half-left.png", "film-prop-1.png"] and pictures(ran[2]) == ["film-framed.png", "film-prop-1.png"]
    assert "The old radio, which is on the right of image 1, becomes exactly the object from image 3" in ran[1]["pos"]["inputs"]["text"]


def test_a_small_figure_is_cast_in_a_cut_out_and_only_there_the_picture_changes(tmp_path, monkeypatch):
    import io
    import json

    from PIL import Image
    b = crew.read(json.dumps({"cast": [{"id": "nora", "look": "a woman of 62"}, {"id": "dan", "look": "a man of 28"}], "place": {"look": "a workshop"},
                              "shots": [{"size": "wide shot", "who": ["nora", "dan"], "action": "x", "seconds": 3}]}))
    film.Film.begin(str(tmp_path), b, False)
    f, ran = film.Film(str(tmp_path), {}, "ffmpeg", comfy=type("C", (), {"upload": lambda s, data, name: name, "start": lambda s: None})()), []
    f._up = True
    f.write("view.json", json.dumps([{"people": [{"who": "nora", "sees": "front", "x": .2, "y": .6, "head": .08, "pose": "sit", "in": True},
                                                 {"who": "dan", "sees": "front", "x": .8, "y": .45, "head": .06, "pose": "stand", "in": True}], "view": {"things": []}}]).encode())
    for x in ("cast-dan.png", "cast-nora.png"):
        f.write(x, b"x")

    def png(size, colour):
        out = io.BytesIO()
        Image.new("RGB", size, colour).save(out, "PNG")
        return out.getvalue()
    monkeypatch.setattr(f, "run", lambda g: ran.append(g) or png((640, 360), (100, 104, 96)))
    from harness import previz
    monkeypatch.setattr(previz, "whole", lambda cfg, c, sheet, side: b"whole")
    made = Image.open(io.BytesIO(f._cast(0, png(f.size, (100, 100, 100)))))
    assert f.has("whole-dan-front.png") and "film-whole-dan-front.png" in json.dumps(ran[1])
    assert made.size == f.size and len(ran) == 2 and "the man" not in ran[0]["pos"]["inputs"]["text"].lower()
    w, h = f.size
    assert made.getpixel((w // 2, 10)) == (100, 100, 100) and made.getpixel((int(w * .8), int(h * .5))) != made.getpixel((w // 2, 10)) or max(
        abs(a - c) for a, c in zip(made.getpixel((int(w * .8), int(h * .5))), (100, 100, 100), strict=True)) <= 1      # its light is taken over at the edge


def test_a_quiet_shot_says_that_it_is_quiet_and_a_camera_beside_nobody_who_walks_glides():
    import json
    b = crew.read(json.dumps({"cast": [{"id": "nora", "look": "a woman of 62"}], "place": {"look": "a workshop"}, "shots": [
        {"size": "medium shot", "who": ["nora"], "move": "side tracking", "action": "Nora listens to the radio", "seconds": 3},
        {"size": "wide shot", "who": ["nora"], "action": "Nora turns", "face": "tired, then Nora smiles", "seconds": 3},
        {"size": "close-up", "who": ["nora"], "action": "Nora looks up", "line": "It plays.", "seconds": 3},
        {"size": "close-up", "who": ["nora"], "action": "Nora sees it and her mouth falls open", "seconds": 3}]}))
    one, two, three, four = (crew.motion(b, n) for n in range(4))
    assert "Nobody speaks" in four and "lips" not in four            # closed lips and an open mouth in one breath: she smiled
    assert "lips stay closed, the faces stay calm and serious." in one and "glides slowly sideways" in one and "same pace" not in one
    assert "Tired, then the woman smiles." in two and "lips stay closed." in two and "serious" not in two
    assert "lips" not in three


def test_a_second_take_has_to_be_better_than_the_first(tmp_path, monkeypatch):
    import json
    b = crew.read(json.dumps({"cast": [], "place": {"look": "a bar"}, "shots": [{"size": "wide shot", "action": "a lamp goes on", "seconds": 3}]}))
    for answer, kept in (('{"better": "A"}', b"take1"), ('{"better": "B"}', b"take2"), ("no idea", b"take2")):
        d = tmp_path / kept.decode() / str(len(answer))
        film.Film.begin(str(d), b, False)
        f, made = film.Film(str(d), {}, "ffmpeg", comfy=type("C", (), {"stop": lambda s: None, "start": lambda s: None, "upload": lambda s, data, name: name})()), []
        f._up = True
        f.write("still1.png", b"x")
        for name, what in (("_take", lambda *a: {}), ("_known", lambda *a: False), ("run", lambda g, made=made: made.append(1) or f"take{len(made)}".encode()), ("_ff", lambda *a: b""), ("score", lambda: None), ("cut", lambda: None)):
            monkeypatch.setattr(f, name, what)
        monkeypatch.setattr(qa, "ask", lambda pics, q: {"ok": False, "problem": "the lamp melts"})
        monkeypatch.setattr(qa, "unload", lambda: None)
        monkeypatch.setattr(media, "see", lambda model, q, pics, side=0, answer=answer: answer)
        f.shoot()
        assert len(made) == 2 and f.read("shot1.mp4") == kept


def test_a_take_that_says_something_else_loses_even_with_better_lips():
    from harness import hear
    assert hear.match("That's Dad's song.", "thats dad song") > hear.ENOUGH > hear.match("That's Dad's song.", "And why is there land?")
    assert hear.match("Hello", "") == 0
    right, wrong = {"words": 1.0, "conf": 3.0, "offset": 0}, {"words": .2, "conf": 8.0, "offset": 0}
    assert film.Film._spoken(right) > film.Film._spoken(wrong) and film.Film._spoken({**right, "conf": 8.0}) > film.Film._spoken(right)
    assert film.Film._spoken({"conf": 8.0, "offset": 0}) > film.Film._spoken({"conf": 1.0, "offset": 0})        # nothing that can listen: the lips decide


def test_a_shot_with_a_line_is_not_painted_over_a_guide(tmp_path, monkeypatch):
    import json
    b = crew.read(json.dumps({"cast": [{"id": "a", "look": "x"}], "place": {"look": "a bar"},
                              "shots": [{"size": "close-up", "who": ["a"], "line": "Hello there", "action": "x", "seconds": 3}]}))
    film.Film.begin(str(tmp_path), b, False)
    f = film.Film(str(tmp_path), {}, "ffmpeg")
    f.write("placed.json", b"[0]")
    monkeypatch.setattr(film.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no guide is made")))
    assert f._guide(0, b"first") == {}


def test_a_shot_with_a_line_is_filmed_from_its_still_alone(tmp_path, monkeypatch):
    import json
    b = crew.read(json.dumps({"cast": [{"id": "a", "look": "x"}], "place": {"look": "a bar"}, "shots": [{"size": "close-up", "who": ["a"], "line": "Hello there", "action": "x", "seconds": 3}]}))
    film.Film.begin(str(tmp_path), b, False)
    f = film.Film(str(tmp_path), {}, "ffmpeg", comfy=type("C", (), {"upload": lambda s, data, name: name, "start": lambda s: None})())
    f._up = True
    f.write("cast-a.png", b"x")
    monkeypatch.setattr(media, "available_models", lambda cfg: {*workflows.LTX, workflows.LTX_DETAIL, workflows.LTX_CAST})
    monkeypatch.setattr(media, "has_nodes", lambda cfg, pack: True)
    g = f._take(0, b"first", {}, seed=1)
    _wired(g)
    assert "cast" not in g and "k1" not in g and "Hello there" in json.dumps(g)


def test_a_shot_with_references_is_filmed_longer_and_loses_its_opening(tmp_path, monkeypatch):
    import json
    b = crew.read(json.dumps({"cast": [], "place": {"look": "a bar"}, "shots": [{"size": "wide shot", "action": "x", "seconds": 3}]}))
    film.Film.begin(str(tmp_path), b, False)
    f, cuts = film.Film(str(tmp_path), {}, "ffmpeg"), []
    monkeypatch.setattr(f, "_take", lambda *a: {})
    monkeypatch.setattr(f, "run", lambda g: b"long")
    monkeypatch.setattr(f, "_ff", lambda *a: cuts.append(a) or b"")
    monkeypatch.setattr(f, "_known", lambda n, guide: False)
    f._film(0, b"first", {})
    assert f.read("shot1.mp4") == b"long" and not cuts
    monkeypatch.setattr(f, "_known", lambda n, guide: True)
    f._film(0, b"first", {})
    assert f"trim=start_frame={film.WARM}" in " ".join(cuts[0]) and film.WARM % 8 == 0


def test_of_three_drafts_of_a_close_up_the_one_most_like_the_chart_stays(tmp_path, monkeypatch):
    import json
    b = crew.read(json.dumps({"cast": [{"id": "nora", "look": "a woman of 62"}], "place": {"look": "a bar"}, "shots": [{"size": "close-up", "who": ["nora"], "action": "x", "seconds": 3}]}))
    film.Film.begin(str(tmp_path), b, False)
    f = film.Film(str(tmp_path), {}, "ffmpeg", comfy=type("C", (), {"stop": lambda s: None, "start": lambda s: None})())
    made = []
    for name, what in (("_in_one_go", lambda: True), ("_faces", lambda n: ["nora"]), ("_chart", lambda n, w: ""), ("_framed", lambda n, fix="": b"x"), ("_place", lambda n, ok: None),
                       ("_cast", lambda n, png: made.append(1) or f"draft{len(made)}".encode()), ("_question", lambda n: ([], ""))):
        monkeypatch.setattr(f, name, what)
    f.write("cast-nora.png", b"chart")
    monkeypatch.setattr(media, "see", lambda model, q, pics, side=0: '{"best": 2}')
    monkeypatch.setattr(qa, "ask", lambda *a: {"ok": True, "problem": ""})
    monkeypatch.setattr(qa, "unload", lambda: None)
    f.stills()
    assert len(made) == 3 and f.read("still1.png") == b"draft2"


def test_the_depth_goes_in_finer_than_256_greys_and_a_close_up_names_only_what_it_shows(tmp_path):
    import json
    have = {*workflows.Z_IMAGE, workflows.Z_FULL, workflows.Z_LITE}
    g = workflows.shaped("d.png", "x", 1088, 1920, have=have, fine="f.png")
    _wired(g)
    assert g["fit"]["inputs"]["image"] == ["whole", 0] and g["fit"]["inputs"]["upscale_method"] != "lanczos" and g["whole"]["inputs"]["blend_factor"] == 1 / 256
    assert workflows.shaped("d.png", "x", 1088, 1920, have=have)["fit"]["inputs"]["image"] == ["load", 0]
    shot = {"who": ["old"], "action": "x", "start": "A loaf lies on the table", "seconds": 3}
    b = crew.read(json.dumps({"cast": [{"id": "old", "look": "a man of 68, a work coat, black trousers, a worn brown apron"}], "place": {"look": "a bakery"},
                              "set": [{"thing": "hanging lamp", "w": .3, "h": .3, "d": .3}, {"thing": "table", "w": 1, "h": 1, "d": 1}],
                              "shots": [{**shot, "size": "close-up"}, {**shot, "size": "medium shot"}]}))
    assert b["set"][0]["round"] and not b["set"][1]["round"]
    film.Film.begin(str(tmp_path), b, True)
    f = film.Film(str(tmp_path), {}, "ffmpeg")
    near, far = f._shaped(0), f._shaped(1)
    assert "work coat" in near and "trousers" not in near and "apron" not in near and "loaf" not in near and "fill the whole picture" in near
    assert "trousers" in far and "loaf" in far


def test_a_draft_that_is_the_photograph_of_the_chart_is_drawn_again():
    import io

    from PIL import Image

    def png(back, front):
        im, out = Image.new("RGB", (240, 240), back), io.BytesIO()
        im.paste(front, (60, 50, 180, 240))
        im.save(out, "PNG")
        return out.getvalue()
    scene = png((40, 25, 15), (90, 60, 40))
    assert film.copied(scene, png((170, 170, 168), (150, 80, 60))) and not film.copied(scene, png((55, 35, 20), (200, 160, 130))) and not film.copied(b"x", b"y")


def test_a_line_is_spoken_several_times_and_the_surest_take_stays(tmp_path, monkeypatch):
    import json
    b = crew.read(json.dumps({"cast": [{"id": "a", "look": "x"}], "place": {"look": "a bar"}, "shots": [{"size": "close-up", "who": ["a"], "line": "Hello", "action": "x", "seconds": 3}]}))
    for scores, kept, takes in (([3, 5, 4, 2], b"take2", 4), ([7, 9], b"take1", 1)):
        d = tmp_path / kept.decode()
        film.Film.begin(str(d), b, False)
        f, made, left = film.Film(str(d), {}, "ffmpeg"), [], list(scores)
        monkeypatch.setattr(f, "_film", lambda n, *a, f=f, made=made: made.append(1) or f.write("shot1.mp4", f"take{len(made)}".encode()))
        monkeypatch.setattr(f, "_lips", lambda n, left=left: {"words": 1.0, "conf": left.pop(0), "offset": 0})
        f._say_it(0, b"", {})
        assert f.read("shot1.mp4") == kept and len(made) == takes


def test_a_real_product_is_drawn_again_large_from_its_photo_and_only_there(tmp_path, monkeypatch):
    import io
    import json

    from PIL import Image

    def png(colour, size):
        out = io.BytesIO()
        Image.new("RGB", size, colour).save(out, "PNG")
        return out.getvalue()
    b = crew.read(json.dumps({"cast": [], "place": {"look": "a kitchen"}, "set": [{"thing": "rose bear", "w": .2, "h": .25, "d": .2, "parts": [[0, .5, 0, .5, .5, .5]]}],
                              "props": [{"thing": "rose bear", "look": "a bear of small roses"}], "shots": [{"size": "medium shot", "who": [], "action": "x", "seconds": 3}]}))
    film.Film.begin(str(tmp_path), b, True)
    f, ran = film.Film(str(tmp_path), {}, "ffmpeg", comfy=type("C", (), {"upload": lambda s, data, name: name, "start": lambda s: None})()), []
    f.write("prop-1.png", b"photo")
    thing = {"thing": "rose bear", "share": .1, "side": "middle"}
    f.write("view.json", json.dumps([{"people": [], "view": {"things": [thing]}}]).encode())
    monkeypatch.setattr(f, "run", lambda g: ran.append(g) or png("red", (1024, 1024)))
    grey = png("grey", f.size)
    assert f._product(0, grey, 0) == grey and not ran                # a drawn prop has no box: nothing to do
    f.write("view.json", json.dumps([{"people": [], "view": {"things": [{**thing, "box": [.4, .45, .6, .55]}]}}]).encode())
    new, (w, h) = Image.open(io.BytesIO(f._product(0, grey, 0))).convert("RGB"), f.size
    middle, corner = new.getpixel((w // 2, h // 2)), new.getpixel((5, 5))
    assert middle[0] > middle[1] + 60 and corner == (128, 128, 128) and "a bear of small roses" in json.dumps(ran[0])


def test_a_sheet_with_a_mistake_is_drawn_again_once(tmp_path, monkeypatch):
    """Buttons on the back of a coat were on the sheet, so they would have been in every shot from behind."""
    import json

    from harness import crew, film, previz, qa
    b = crew.read(json.dumps({"title": "x", "medium": "stop motion", "cast": [{"id": "otto", "look": "a felt man"}], "place": {"look": "a fridge", "light": "the fridge lamp in the ceiling, soft white light from above"},
                              "set": [{"thing": "fridge lamp", "w": 1, "h": .2, "d": .5, "y": 4}, {"thing": "butter", "w": 1, "h": .5, "d": 1}], "shots": [{"who": ["otto"], "action": "Otto looks up"}]}))
    film.Film.begin(str(tmp_path), b, True)
    looks, said = [], [{"ok": False, "problem": "buttons on the back", "fix": "Plain cloth on the back."}, {"ok": True, "problem": ""}]
    monkeypatch.setattr(previz, "character_sheet", lambda cfg, c, look, *a, **k: looks.append((look, k)) or f"sheet {len(looks)}".encode())
    monkeypatch.setattr(qa, "ask", lambda pics, q: said.pop(0))
    monkeypatch.setattr(qa, "unload", lambda: None)
    f = film.Film(str(tmp_path), {}, "ffmpeg", comfy=type("C", (), {"stop": lambda s: None, "start": lambda s: None})())
    monkeypatch.setattr("harness.media.unload_llms", lambda: None)
    f.cast()
    assert not said and len(looks) == 2 and "Plain cloth" in looks[1][0] and looks[0][1] == {"heads": 2.7} and f.read("cast-otto.png") == b"sheet 2" and f.read("cast-otto.before.png") == b"sheet 1"
    monkeypatch.setattr(f, "_view", lambda n: [{"thing": "butter"}])
    assert "lamp" not in f._light(0) and "soft white light" in f._light(0).lower()
    monkeypatch.setattr(f, "_view", lambda n: [{"thing": "fridge lamp"}])
    assert "lamp" in f._light(0)


def test_a_scrap_beside_the_body_is_taken_off_a_chart():
    from PIL import Image, ImageDraw

    from harness import previz
    m = Image.new("L", (768, 1344), 0)
    d = ImageDraw.Draw(m)
    d.rectangle((300, 200, 600, 1300), fill=255)
    body = m.copy()
    d.ellipse((60, 100, 200, 300), fill=255)                      # the second face
    got = previz._one(m)
    assert got.getpixel((130, 200)) == 0 and got.tobytes() == body.tobytes()
    assert previz._one(body) is body


def test_a_hair_on_top_of_the_head_is_not_taken_for_the_head():
    from PIL import Image, ImageDraw

    from harness import previz
    m = Image.new("L", (896, 1152), 0)
    d = ImageDraw.Draw(m)
    d.ellipse((230, 180, 670, 800), fill=255)                     # the head
    d.rectangle((60, 820, 840, 1152), fill=255)                   # the shoulders
    d.rectangle((350, 700, 550, 830), fill=255)
    plain = previz._shoulders(m)
    d.line((450, 40, 455, 200), fill=255, width=12)
    assert 780 <= plain <= 840 and abs(previz._shoulders(m) - plain) <= 12


def test_three_wrong_sheets_stop_the_film_before_it_is_shot(tmp_path, monkeypatch):
    import json

    import pytest

    from harness import crew, film, previz, qa
    b = crew.read(json.dumps({"title": "x", "medium": "stop motion", "cast": [{"id": "otto", "look": "a felt man"}], "place": {"look": "a fridge", "light": "soft"},
                              "set": [{"thing": "butter", "w": 1, "h": .5, "d": 1}], "shots": [{"who": ["otto"], "action": "Otto looks up"}]}))
    film.Film.begin(str(tmp_path), b, True)
    drawn = []
    monkeypatch.setattr(previz, "character_sheet", lambda *a, **k: drawn.append(1) or b"sheet")
    monkeypatch.setattr(qa, "ask", lambda pics, q: {"ok": False, "problem": "two faces", "fix": "One face."})
    monkeypatch.setattr(qa, "unload", lambda: None)
    monkeypatch.setattr("harness.media.unload_llms", lambda: None)
    f = film.Film(str(tmp_path), {}, "ffmpeg", comfy=type("C", (), {"stop": lambda s: None, "start": lambda s: None})())
    with pytest.raises(RuntimeError, match="otto in 3 tries: One face"):
        f.cast()
    assert len(drawn) == 3 and not f.has("cast-otto.png") and f.has("cast-otto.refused.png")


def test_a_wrong_product_is_drawn_again_alone_and_kept_only_when_it_is_right(tmp_path, monkeypatch):
    import io
    import json

    from PIL import Image

    from harness import film, qa

    def png(c):
        b = io.BytesIO()
        Image.new("RGB", (400, 700), c).save(b, "PNG")
        return b.getvalue()
    f = film.Film.__new__(film.Film)
    f.say, f._up, f.count = lambda s: None, True, 2
    monkeypatch.setattr(film.Film, "c", type("C", (), {"stop": lambda s: None})())
    f.b = {"product": "bear", "props": [{"thing": "bear", "look": "red roses"}], "shots": [{}, {}]}
    monkeypatch.setattr(film.Film, "path", lambda s, n: str(tmp_path / n))
    monkeypatch.setattr(film.Film, "_view", lambda s, n: [{"thing": "bear", "box": [.3, .3, .7, .7]}])
    monkeypatch.setattr(film.Film, "_product", lambda s, n, old, k, fix="": asked.append(fix) or png("green"))
    asked, bad, good = [], {"ok": False, "problem": "it has a nose", "fix": "no nose"}, {"ok": True, "problem": ""}
    monkeypatch.setattr(qa, "unload", lambda: None)
    f.write("prop-1.png", png("red"))
    for n in (1, 2):
        f.write(f"still{n}.png", png("blue"))
    answers = [bad, bad, good, bad]
    monkeypatch.setattr(qa, "ask", lambda pics, q: answers.pop(0))
    f._again(f._wares([0, 1]))
    px = [Image.open(tmp_path / f"still{n}.png").getpixel((5, 5)) for n in (1, 2)]
    assert asked == [" no nose"] * 2 and px == [(0, 128, 0), (0, 0, 255)] and not answers
    assert [json.loads(x)["mended"] for x in (tmp_path / "notes.jsonl").read_text().splitlines()] == [True, False]


def test_every_shot_gets_the_room_of_the_wide_one_and_a_worse_still_is_not_kept(tmp_path, monkeypatch):
    import io
    import json
    import subprocess

    from PIL import Image, ImageDraw

    from harness import film, qa

    def png(colour, *boxes, size=(1088, 1920)):
        b, im = io.BytesIO(), Image.new("RGB", size, colour)
        for box, c in boxes:
            ImageDraw.Draw(im).rectangle([box[0] * size[0], box[1] * size[1], box[2] * size[0], box[3] * size[1]], fill=c)
        im.save(b, "PNG")
        return b.getvalue()
    shot = lambda size, who: {"size": size, "who": who, "action": "x", "seconds": 3}                                       # noqa: E731
    b = crew.read(json.dumps({"medium": "live action", "cast": [{"id": "walter", "look": "an old man"}], "place": {"look": "a kitchen"},
                              "set": [{"thing": "table", "w": 1, "h": .7, "d": 1}], "shots": [shot("close-up", ["walter"]), shot("wide shot", ["walter"]), shot("medium shot", ["walter"])]}))
    film.Film.begin(str(tmp_path), b, True)
    f, ran = film.Film(str(tmp_path), {}, "ffmpeg", comfy=type("C", (), {"upload": lambda s, data, name: name, "start": lambda s: None, "stop": lambda s: None})()), []
    monkeypatch.setattr("harness.media.unload_llms", lambda: None)
    monkeypatch.setattr(f, "_in_one_go", lambda: True)
    monkeypatch.setattr(f, "_question", lambda n: (n,))
    monkeypatch.setattr(f, "_view", lambda n: [{"thing": "table"}])
    man, phone = (.1, .3, .5, .9), (.7, .6, .8, .7)
    for i in range(3):
        f.write(f"still{i + 1}.png", png("blue", (man, "white"), (phone, "black")))

    def mockup(cmd, **k):
        assert cmd[cmd.index("--room") + 1].startswith("2=")                                   # the wide one lends its room
        for n in (1, 3):
            f.write(f"room{n}.png", png("yellow"))
            f.write(f"who{n}.png", png("black", (man, "red"), (phone, "lime")))
        return subprocess.CompletedProcess(cmd, 0, json.dumps([{"shot": n, "loose": [{"thing": "phone", "box": phone}, {"thing": "plate", "box": (.75, .6, .9, .7)}]} for n in (1, 3)]), "")
    monkeypatch.setattr(film.subprocess, "run", mockup)

    def run(g):
        ran.append(g)
        return png("black", (man, "white")) if any(x["class_type"] == "RemoveBackground" for x in g.values()) else png("green")
    monkeypatch.setattr(f, "run", run)
    monkeypatch.setattr(qa, "ask", lambda n: {"ok": n == 0, "problem": "" if n == 0 else "a second man"})
    monkeypatch.setattr(qa, "unload", lambda: None)
    f._one_room({})
    laid = Image.open(tmp_path / "laid1.png")
    at = lambda im, x, y: im.getpixel((int(x * 1088), int(y * 1920)))                                                      # noqa: E731
    assert at(laid, .3, .6) == (255, 255, 255) and at(laid, .75, .65) == (0, 0, 0) and at(laid, .75, .2) == (255, 255, 0)   # the man, the phone, the room
    assert len(ran) == 6 and "the phone and the plate" in json.dumps(ran)                      # each: cut out, one photograph, what overlaps back in one go
    assert max(abs(x - y) for x, y in zip(at(Image.open(tmp_path / "still1.png"), .75, .2), (0, 128, 0), strict=True)) <= 2 and at(Image.open(tmp_path / "still2.png"), .75, .2) == (0, 0, 255)
    assert f.read("still3.png") == f.read("still3.own.png")                                   # the check liked it less
    f._one_room({})
    assert len(ran) == 6                                                                      # done once


def test_pictures_that_were_there_already_are_not_repainted(tmp_path, monkeypatch):
    """Five stills repaired by hand went through the room pass again, and the bear came out with the ears of a cat."""
    import json
    shot = {"size": "medium shot", "who": [], "action": "x", "seconds": 3}
    b = crew.read(json.dumps({"medium": "live action", "cast": [], "place": {"look": "a flat"}, "set": [{"thing": "bed", "w": 1, "h": .5, "d": 2}], "shots": [shot, shot]}))
    film.Film.begin(str(tmp_path), b, True)
    f, passes = film.Film(str(tmp_path), {}, "ffmpeg"), []
    monkeypatch.setattr(qa, "unload", lambda: None)
    monkeypatch.setattr(f, "_one_room", passes.append)
    monkeypatch.setattr(f, "_pieces", lambda todo: [])
    monkeypatch.setattr(f, "_closer", lambda todo: todo)
    f.write("still1.png", b"by hand")
    f.stills()
    assert len(passes) == 1                              # shot 2 was drawn now
    f.write("still2.png", b"by hand")
    f.stills()
    assert len(passes) == 1


def test_a_caption_is_gone_when_the_next_one_comes(tmp_path):
    """Two at once stood on two lines, and "So he ran." jumped down when the one before it went."""
    f = film.Film.__new__(film.Film)
    f.folder, f.tall, f.b = str(tmp_path), True, {}
    f.size = (1088, 1920)
    assert f._captions([(0.0, 0.0, 2.0, "Somebody left this in the lift.")])
    assert [x.split("}")[1] for x in (tmp_path / "words.ass").read_text(encoding="utf-8").splitlines() if x.startswith("Dialogue")] == ["Somebody left this", "in the lift."]     # no word alone
    assert f._captions([(1.0, 0.0, 1.0, "It opened eleven times."), (2.1, 1.0, 2.0, "So he ran.")])
    rows = [x.split(",") for x in (tmp_path / "words.ass").read_text(encoding="utf-8").splitlines() if x.startswith("Dialogue")]
    assert rows[0][2] <= rows[1][1] and rows[-1][2] > rows[-1][1]
    assert f._captions([(0.0, 0.0, 1.0, "He tried to get it back."), (5.0, 1.0, 2.0, "He ran.")])      # said in one second, read in the silence behind it
    rows = [x.split(",") for x in (tmp_path / "words.ass").read_text(encoding="utf-8").splitlines() if x.startswith("Dialogue")]
    assert float(rows[1][1].split(":")[2]) >= .8 and float(rows[1][2].split(":")[2]) < 5


def test_a_room_keeps_its_colours_and_the_new_picture_its_light():
    from PIL import Image
    wall, blue = Image.new("RGB", (320, 320), (200, 180, 140)), Image.new("RGB", (320, 320), (150, 180, 200))
    blue.paste((75, 90, 100), (0, 0, 160, 320))                                            # a shadow on the left stays one
    made = film.Film._tint(blue, wall)
    (r, g, b), dark = made.getpixel((280, 160)), made.getpixel((40, 160))
    assert r > g > b and dark[0] > dark[2] and sum(dark) < .6 * (r + g + b)


def test_a_late_voice_is_moved_onto_the_lips_and_kept_only_when_that_helped(tmp_path, monkeypatch):
    from harness import spoken
    f = film.Film.__new__(film.Film)
    f.folder, f.ffmpeg, moved = str(tmp_path), "ffmpeg", []
    monkeypatch.setattr(spoken, "pcm", lambda ff, p: "sound")
    monkeypatch.setattr(spoken, "save", lambda *a: None)
    monkeypatch.setattr(spoken, "moved", lambda s, k: moved.append(k) or s)
    monkeypatch.setattr(f, "_ff", lambda *a: f.write("shot1.late.mp4", b"moved"))
    for after, stays in ((0, b"moved"), (-4, b"as it was")):
        f.write("shot1.mp4", b"as it was")
        monkeypatch.setattr(f, "_lips", lambda n, after=after: {"offset": after, "words": 1})
        assert f._on_the_lips(0, {"offset": -4, "words": 1})["offset"] == after and f.read("shot1.mp4") == stays
    assert moved == [-4, -4] and [x.name for x in tmp_path.iterdir()] == ["shot1.mp4"]
    assert f._on_the_lips(0, {"offset": -1})["offset"] == -1 and f._on_the_lips(0, None) is None and len(moved) == 2
