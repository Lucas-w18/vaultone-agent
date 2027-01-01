"""Pictures on their way to a model."""
import os

import httpx
import pytest

from harness import media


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


def test_a_render_is_stopped_for_the_owner_and_made_again(tmp_path, monkeypatch):
    """A shot takes minutes; the owner's chat waited for the whole film."""
    from harness import gpu, media
    told, waits = [], [True]

    class Http:
        def post(self, url, json=None, timeout=0):
            told.append((url.rsplit("/", 1)[-1], (json or {}).get("prompt_id")))
            return type("R", (), {"status_code": 200, "json": lambda s: {"prompt_id": f"job{sum(t[0] == 'prompt' for t in told)}"}})()

        def get(self, url, timeout=0):
            pid = url.rsplit("/", 1)[-1]
            body = ({"job2": {"status": {"completed": True}, "outputs": {"9": {"videos": [{"filename": "a.mp4", "type": "output"}]}}}} if pid == "job2" else {} if pid == "job1"
                    else {"queue_running": [[0, "job1"]] if ("interrupt", "job1") not in told else []})
            return type("R", (), {"status_code": 200, "json": lambda s: body})()
    monkeypatch.setattr(media, "ahead", lambda: waits[0] and any(t[0] == "prompt" for t in told))
    monkeypatch.setattr(media, "unload_llms", lambda: None)

    def way(clean):
        if any(t[0] == "interrupt" for t in told) and waits[0]:
            clean()
            waits[0] = False
            return True
        return False
    monkeypatch.setattr(media, "give_way", way)
    monkeypatch.setattr(media.time, "sleep", lambda s: None)
    c = media.Comfy({"comfy_dir": str(tmp_path)}, Http())
    monkeypatch.setattr(c, "start", lambda: told.append(("start", None)))
    assert c.run({"1": {}}) == [{"filename": "a.mp4", "type": "output"}]
    assert [t[0] for t in told] == ["prompt", "queue", "interrupt", "free", "start", "prompt"] and gpu.ahead() is False


def test_a_picture_can_be_made_with_only_the_thing_in_it():
    from harness import workflows as wf
    g = wf.cut_out({"9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "x"}}, "8": {"class_type": "VAEDecode", "inputs": {}}})
    out = g[g["9"]["inputs"]["images"][0]]
    assert out["class_type"] == "JoinImageWithAlpha" and out["inputs"]["image"] == ["8", 0] == g["cut_mask"]["inputs"]["image"]
    assert g[out["inputs"]["alpha"][0]]["class_type"] == "InvertMask"


def test_two_things_made_in_one_second_are_two_files(tmp_path, monkeypatch):
    from harness import media
    monkeypatch.setattr(media.time, "strftime", lambda *_: "20000101-120000")
    a, b = (media.save(str(tmp_path), x, "a door", ".wav", {"title": x.decode()}) for x in (b"open", b"close"))
    assert (tmp_path / a).read_bytes() == b"open" and (tmp_path / b).read_bytes() == b"close"
    assert media.save(str(tmp_path), b"x", "a door", ".png", {}).endswith("-3.png")       # its .json would have been the sound's


def test_the_models_of_this_home_are_the_ones_asked(temp_home):
    from harness import media
    temp_home.mkdir(parents=True, exist_ok=True)
    other = temp_home.parent / "other"
    other.mkdir()
    (other / "models.yaml").write_text("models:\n  editor:\n    provider: llamacpp\n    model: chosen\n", encoding="utf-8")
    os.environ["VAULTONE_HOME"] = str(other)
    assert media.local_model("editor")["model"] == "chosen"


def test_the_model_of_the_server_setup_made_leaves_the_card_too(tmp_path, monkeypatch):
    """Only port 8080 was asked: the chat model of a new install stayed beside every render."""
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path))
    monkeypatch.setattr(media.os.path, "expanduser", lambda p: str(tmp_path / "nobody"))
    (tmp_path / "models.yaml").write_text("models:\n  main: {provider: llamacpp, model: m, base_url: 'http://127.0.0.1:8090/v1'}\n"
                                          "  far: {provider: llamacpp, model: m, base_url: 'http://10.0.0.5:8080/v1'}\n  paid: {provider: openai, model: m}\n")
    assert media.llama_servers() == ["http://127.0.0.1:8090"]
    asked, on = [], [True]

    def answer(r):
        asked.append((r.url.port, r.url.path))
        if r.url.path == "/models/unload":
            on[0] = False
        return httpx.Response(200, json={"data": [{"id": "m", "status": {"value": "loaded" if on[0] else "unloaded"}}], "models": []})
    media.unload_llms(httpx.Client(transport=httpx.MockTransport(answer)))
    assert (8090, "/models/unload") in asked and not on[0]
    for broken in ("", "models: 3", "models: {a: 3}", "a: ["):
        (tmp_path / "models.yaml").write_text(broken)
        assert media.llama_servers() == []


def _bytes(im, kind="PNG", **kw):
    import io
    im.save(out := io.BytesIO(), kind, **kw)
    return out.getvalue()


def _seen(b64):
    import base64
    import io

    from PIL import Image
    return Image.open(io.BytesIO(base64.b64decode(b64)))


def test_a_part_of_a_picture_is_the_part_that_was_named():
    from PIL import Image
    im = Image.new("RGB", (300, 300))
    for r in range(3):
        for c in range(3):
            im.paste((r * 100, c * 100, 0), (c * 100, r * 100, c * 100 + 100, r * 100 + 100))
    for area, r, c in (("top middle", 0, 1), ("bottom center", 2, 1), ("middle left", 1, 0), ("right middle", 1, 2), ("middle", 1, 1), ("top left", 0, 0), ("bottom", 2, 1)):
        part = _seen(media.image_b64(media.crop(_bytes(im), area)))
        got = part.getpixel((part.width // 2, part.height // 2))
        assert abs(got[0] - r * 100) < 12 and abs(got[1] - c * 100) < 12, area


def test_a_drawing_on_nothing_and_a_phone_photo_look_the_way_a_person_sees_them():
    from PIL import Image
    line = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    line.paste((0, 0, 0, 255), (90, 0, 110, 200))
    for data in (_bytes(line), _bytes(line.quantize())):
        seen = _seen(media.image_b64(data)).convert("L")
        assert seen.getpixel((20, 20)) > 240 and seen.getpixel((100, 100)) < 15
        assert _seen(__import__("base64").b64encode(media.as_png(data))).getpixel((20, 20)) == (255, 255, 255)
    side = Image.new("RGB", (400, 300), "white")
    side.paste("red", (0, 0, 60, 300))                         # the left edge of what the phone stored is the top of what it shows
    (exif := side.getexif())[274] = 6
    photo = _bytes(side, "JPEG", exif=exif)
    for size in (1280, 200):
        seen = _seen(media.image_b64(photo, size))
        assert seen.height > seen.width and seen.getpixel((seen.width // 2, 5))[1] < 40
    assert _seen(__import__("base64").b64encode(media.crop(photo, "top"))).size == (300, 200)


def test_timed_out_render_is_stopped(tmp_path, monkeypatch):
    c = media.Comfy({"comfy_dir": str(tmp_path)})
    stopped = []
    monkeypatch.setattr(media, "give_way", lambda free: False)
    monkeypatch.setattr(c, "_submit", lambda graph: "shot")
    monkeypatch.setattr(c, "_stop_job", lambda pid, **kw: stopped.append(pid))
    with pytest.raises(RuntimeError, match="longer"):
        c.run({}, timeout=0)
    assert stopped == ["shot"]


def test_failed_fetch_leaves_no_picture(tmp_path, monkeypatch):
    from types import SimpleNamespace

    def fetch(file):
        raise httpx.ReadError("connection lost")
    client = SimpleNamespace(start=lambda: None, run=lambda graph: [{"filename": "x.png"}], fetch=fetch, free=lambda: None)
    monkeypatch.setattr(media, "_stop_later", lambda: None)
    with pytest.raises(httpx.ReadError):
        media.generate({}, str(tmp_path), {}, "a ball", comfy=client, unload=lambda: None)
    assert not list((tmp_path / "media").iterdir())
