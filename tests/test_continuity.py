import json
from contextlib import contextmanager

import pytest
from PIL import Image

from scripts import continuity as trial


def sidecar(*keys):
    return {"tool": "make_ad", "scenes": [f"woman at the door  [{trial.ads.CAMERAS[k]}]" for k in keys]}


@pytest.mark.parametrize("interiors", [None, [1, 2]])
def test_location_references(tmp_path, monkeypatch, interiors):
    rows = trial.plan(sidecar("talk", "macro", "pov", "static"), "raincoat", 50)
    refs = []
    for name, color in zip(("product", "cast", "location"), ("blue", "red", "green")):
        path = tmp_path / f"{name}.png"
        Image.new("RGB", (10, 10), color).save(path)
        refs.append(path)
    locked = False
    calls = []

    @contextmanager
    def turn():
        nonlocal locked
        locked = True
        yield
        locked = False

    class Client:
        def up(self):
            return True

        def upload(self, data, name):
            assert locked
            return data

        def run(self, graph):
            assert locked
            calls.append(graph)
            return [(graph["extra"] or [graph["item"]])[-1]]

        def fetch(self, result):
            return result

    def scene(cfg, item, prompt, extra, magic):
        assert not magic
        return dict(item=item, extra=extra, prompt=prompt, noise={"inputs": {}})

    monkeypatch.setattr(trial.gpu, "model_turn", turn)
    monkeypatch.setattr(trial.media, "Comfy", lambda cfg: Client())
    monkeypatch.setattr(trial.workflows, "ideogram_scene", scene)
    out = tmp_path / "review"
    trial.compare({"ideogram": True}, rows, *refs, out, interiors=interiors)
    product, cast, location = [trial.media.as_png(p.read_bytes()) for p in refs]
    assert not locked
    saved = json.loads((out / "plan.json").read_text())
    for i, row in enumerate(rows):
        a = calls.pop(0)
        assert a["extra"] == ([cast] if i in (0, 3) else [])
        if interiors is not None:
            selected = i + 1 in interiors
            assert saved[i].pop("add_room") == selected
            if not selected:
                assert (out / f"location{i+1}.png").read_bytes() == (out / f"cutout{i+1}.png").read_bytes()
                continue
        b = calls.pop(0)
        assert a["item"] == b["item"] == product
        assert b["extra"] == ([location] if interiors is None else a["extra"] + [location])
        assert a["prompt"] == b["prompt"] == row["prompt"]
        assert a["noise"] == b["noise"] == {"inputs": {"noise_seed": 50 + i}}
    assert not calls and saved == rows
    with Image.open(out / "comparison.png") as sheet:
        assert sheet.size == (1024, 896)
    with pytest.raises(FileExistsError):
        trial.compare({"ideogram": True}, rows, *refs, out)


def test_continuity_rejects_bad_camera_seed_and_disabled_model(monkeypatch):
    for invalid in ([], [0], [1, 2]):
        with pytest.raises(ValueError, match="one-based"):
            trial.compare({}, [{}], None, None, None, None, interiors=invalid)
    with pytest.raises(ValueError, match="camera"):
        trial.plan({"tool": "make_ad", "scenes": ["unknown"]}, "", 0)
    with pytest.raises(ValueError, match="seed"):
        trial.plan(sidecar("talk", "macro"), "", 2**64 - 1)
    monkeypatch.delenv("VAULTONE_IDEOGRAM", raising=False)
    with pytest.raises(ValueError, match="Ideogram"):
        trial.compare({"ideogram": False}, [], None, None, None, None)


def _two_shots(tmp_path):
    import json

    from harness import crew, film, paths
    b = crew.read(json.dumps({"place": {"look": "park"}, "shots": [{"action": "a ball rolls", "seconds": 2}, {"action": "it stops", "join": "continue", "seconds": 2},
                                                                  {"action": "a dog comes", "seconds": 2}]}))
    film.Film.begin(str(tmp_path), b, True)
    return film.Film(str(tmp_path), {}, paths.find_ffmpeg(), comfy=object())


def test_a_shot_that_goes_on_starts_on_the_very_last_frame(tmp_path):
    import io

    import pytest
    from PIL import Image
    f = _two_shots(tmp_path)
    if not f.ffmpeg:
        pytest.skip("needs ffmpeg")
    f._ff("-f", "lavfi", "-i", "nullsrc=s=32x32:r=24:d=2,geq=lum=20+4*N:cb=128:cr=128", "-c:v", "libx264", "-qp", "0", f.path("shot1.mp4"))
    raw = f._ff("-i", f.path("shot1.mp4"), "-pix_fmt", "rgb24", "-f", "rawvideo", "-")[::32 * 32 * 3]
    assert Image.open(io.BytesIO(f._first(1))).getpixel((0, 0))[0] == raw[-1] != raw[-4]


def test_a_changed_still_films_the_shots_that_go_on_from_it_again(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from harness import workflows
    f = _two_shots(tmp_path)
    for n in ("still1.png", "shot1.mp4", "shot2.mp4", "shot3.mp4"):
        f.write(n, b"blue")
    monkeypatch.setattr(workflows, "scene", lambda *a, **k: {})
    monkeypatch.setattr(type(f), "c", SimpleNamespace(upload=lambda *a: "x"))
    f.run = lambda graph: b"red"
    f.touch(0, "make the ball red")
    assert f.read("still1.png") == b"red" and [f.has(f"shot{i}.mp4") for i in (1, 2, 3)] == [False, False, True]


def test_failed_plan_is_built_again(tmp_path, monkeypatch):
    from pathlib import Path
    f = _two_shots(tmp_path)
    f.write("mock1.mp4", b"source")
    attempts = []

    def encode(*args):
        attempts.append(args[-1])
        Path(args[-1]).write_bytes(b"partial" if len(attempts) == 1 else b"complete")
        if len(attempts) == 1:
            raise RuntimeError("ffmpeg failed")
    monkeypatch.setattr(f, "_ff", encode)
    with pytest.raises(RuntimeError):
        f.plan()
    assert not Path(attempts[0]).exists()
    f.plan()
    assert f.read("plan.mp4") == b"complete"


def test_interrupted_outside_view_is_rebuilt(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from harness import film
    f = _two_shots(tmp_path)
    runs = []

    def draw(*args, **kwargs):
        runs.append(1)
        for n in range(1, f.count + 1):
            f.write(f"mock{n}.mp4", b"plan")
            f.write(f"depth{n}.mp4", b"depth")
        if len(runs) == 1:
            return SimpleNamespace(returncode=1, stderr="outside view failed")
        return SimpleNamespace(returncode=0, stdout=json.dumps([{}] * f.count))
    monkeypatch.setattr(f, "_apart_first", lambda: None)
    monkeypatch.setattr(film.subprocess, "run", draw)
    with pytest.raises(RuntimeError, match="outside view"):
        f.mock()
    f.mock()
    f.mock()
    assert len(runs) == 2 and f.has("view.json")
